"""issues — 이슈 목록·상세 렌더와 폼 처리(/issues).

핸들러 반환 계약은 meetings 와 같다: (code, body, location). location 이 있으면
라우터가 302 한다. 제목·태그는 회의록 STT 를 거쳐 외부 발언이 섞이므로 렌더는
전부 ui.esc, 본문만 md_html(escape-first).

입력 요소에 type="text" 를 반드시 쓴다 — 공통 CSS(web/shell.css)가 `input[type=text]` 로
걸려 있어(속성 선택자는 명시된 것만 잡는다) 빼면 폰에서 글자가 16px 미만이 되고
iOS 사파리가 포커스마다 화면을 확대한다."""
import contextlib
import datetime as _dt
import functools
import glob
import hashlib
from html import unescape as _unescape
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import urllib.parse
from typing import NamedTuple

import askcopy    # 팀원 요청 사본 — 사슬 칸의 요청 표(`chain_mark_asks`, 이슈 #20494 판 3)
import askcard    # 팀원 요청 카드 자리·「요청 카드에서 답하기」 줄(이슈 #20494 판 2 Task 6)
import auth       # 요청의 사람·쓰기 토큰 — auth 는 issues 를 안 부른다
import chain_state  # 사슬 상태 판정(이슈 #1947) — chain_state 는 issues 를 안 부른다(읽기만)
import claude_run
import customer_doors
import commits    # 이 판의 문서 칸이 커밋 합본·발견 스캔을 쓴다(이슈 #1331) — commits 는 issues 를 안 부른다
import coord      # 조정자 호출(이슈 #841) — coord 는 issues 를 함수 안에서만 부른다(순환 없음)
import decision_graph
import defaults
import dispatch
import donefacts  # 인계 받은 이슈 표지·후속 찾기(이슈 #20414) — donefacts 는 issues 를 안 부른다
import driver
import errand
import handdep      # 인계로 닫힌 선행을 받은 이슈로 옮기기(이슈 #20539) — issues 를 안 부른다
import disposition  # 위임대기 판의 띄움 막기(이슈 #1963) — disposition 은 issues 를 함수 안에서만 부른다
import inbox      # 화면 마킹 머리말(이슈 #1120) — inbox 는 issues 를 함수 안에서만 부른다(순환 없음)
import issue_docs  # 「이 판의 문서」 칸(이슈 #1331)
import issue_face  # 리포트 행의 확인 수(이슈 #20621)
import issue_file
import issue_file_view
import markreq
import issue_report
import issuesec     # 본문의 절 주소와 그 절만의 조각(이슈 #20839) — issues 를 안 부른다
import issuegraph   # 이슈 둘레(#20806) — issuegraph 는 issues 를 안 부른다
import issue_summary
import issuestage  # 단계 낱말(이슈 #20356 단계 상한) — 순수 모듈
import launchgate
import launch_answer   # 보통 결정 카드의 답으로 띄워도 되나(이슈 #20724)
import launchmode   # 승인을 받는 방향의 「멈추는 자리」 절(이슈 #20611) — launch_answer, launchmode 는 issues 를 안 부른다
import ledger
import links
import livewatch_view  # 이 일 지켜보기(이슈 #20791) — issues 는 함수 안에서만 부른다
import merge_band  # 머지 진행 띠(이슈 #1328) — merge_band 는 issues 를 안 부른다
import migrate    # 옮긴 안내 행·옮기지 않은 부모(이슈 #1165 A10) — migrate 는 issues 를 안 부른다
import mirror
import movedrow
import oldissues
import pclost_view  # 끊긴 PC 의 이슈의 앞일과 고르기(이슈 #20676)
import pcmark     # 다른 PC 가 있나(이슈 #20676) — pcmark 는 issues 를 안 부른다
import plainchat      # 일반 대화(이슈 #20544) — 이름과 주소. 이 모듈이 부르는 그쪽 함수는 모두 함수 안에서 issues 를 싣는다
import preflight
import project_file
import prompt_pieces  # 알림 줄(⑨, 결정 947.23) — 기본 bin/notify, 플러그인이 바꿔 낄 수 있다
import recheck    # 다시 챙길 날(이슈 #20147) — 표준 라이브러리만 싣는다
import repo_pick  # 저장소 고르기(이슈 #20028) — repo_pick 은 issues 를 안 부른다
import repo_state
import repos
import requirement  # 요건 줄(이슈 #1556) — 새 이슈를 어느 요건에 달지, requirement 는 issues 를 안 부른다
import reserve    # 예약 낱말 — reserve 는 issues 를 안 부른다
import req_card  # 요건 카드 그리기(이슈 #1556) — req_card 는 issues 를 부를 때만 늦게 부른다
import resvact    # 예약 걸기와 취소(이슈 #20018) — resvact 는 issues 를 안 부른다
import resvtime   # 예약 때 꼴(이슈 #20485 3-2) — 순수 모듈
import projects   # D-day 알약 재사용(순환 없음 — projects 는 issues 를 안 쓴다)
import notify
import pace        # 처리량 단계(이슈 #20511 판 2) — 두 동시 상한을 늘이고 줄인다. pace 는 issues 를 안 부른다
import pcs        # 발사문의 「쓸 수 있는 PC」 절(이슈 #20228 판 3) — pcs 는 issues 를 안 부른다
import condwake  # 기다림의 깨울 대상 표지(이슈 #20348) — condwake 는 issues 를 안 부른다
import farwait     # 다른 PC 를 기다리며 맡겨 둔 것(이슈 #20676) — farwait 는 tracker 만 싣는다
import pan_ledger  # 판 장부(이슈 #1779) — 다시 등록 때 상태 줄을 옮긴다. pan_ledger 는 issues 를 안 부른다
import plugin_registry  # 이슈 채팅 카드 조각(⑦ `issue.chat_card`, 판 G)
import scopeout  # 합격선의 「밖」 맞추기(이슈 #20836)
import secretary_ledger  # 조수 원장(이슈 #20111) — 표준 라이브러리만 싣는다
import sessionchat
import sessguard
import textlinks
import teamrange  # 팀 번호대 판정(이슈 #2294 판 C) — 표준 라이브러리만 싣는다
import tracker
import ui
import work       # 살려 둠이 늦춘 멈춤 일을 거둔다(이슈 #1159) — work 는 issues 를 안 부른다
import workspan   # 일 끝남·일 아직 알림(이슈 #20134 판 B) — workspan 은 issues 를 안 부른다
import sessionref
import timeline   # 이슈 상세 시간순 기록(이슈 #1081)
from mdrender import md_html
import config
from config import OPS_SVC_BASE
import wdhome

# kind → MSR 아이콘(ligature). 이모지 상수(옛 tracker.KIND_EMOJI)의 화면 계층
# 대체 — 아이콘은 렌더 소유라 데이터 계층(tracker)에 두지 않는다.
KIND_ICON = {"urgent": "priority_high", "dated": "event",
             "unblock": "door_open", "normal": "circle"}

# 돌아갈 수 있는 곳 — 폼이 정하되 여기 밖이면 오픈 리다이렉트가 되므로 목록으로 접는다.
# **살아 있는 화면만 든다.** 접힌 경로(`console.ABSORBED` 키)를 여기 두면
# `safe_back` 이 그대로 통과시켜 `POST → 302 접힌곳 → 302 최종` 으로 두 번
# 튄다 — 흡수처를 최종 목적지로 직행시킨 이 저장소의 관례를 허용목록 한 줄이
# 뒤집는 꼴이다. `/verdict` 가 접히며 실제로 그렇게 남았고(리뷰 I1),
# `test_backs_holds_no_folded_path` 가 다음 접기 때 같은 자리를 다시 잡는다.
BACKS = ("/", "/issues", "/plan", "/plan?tab=scan",
         "/inbox",
         # 1층 배선(spec 1-2, 2026-09-06) — 이 화면에서 이슈로 들어갔다 돌아올 때 조용히
         # /issues 로 접히던 넷. `/code` 는 루트만: 깊은 경로(`/code/<repo>/<ref>/...`)의
         # 복귀는 셸(spec §2)이 패널로 해결한다 — 접두 허용을 만들면 정확 일치 보장이 사라진다.
         "/search", "/code", "/merge", "/notifications",
         # `/decisions`(결정 대기함, 이슈 #404) — 카드의 이슈 링크가
         # `?back=/decisions` 를 그대로 싣는다. 위 넷과 같은 이유.
         "/decisions",
         # `/live`(관전, 2026-09-07)는 아직 이슈로 들어가는 링크가 없다 — 여기 둔
         # 것은 **다음에 그 링크가 생겼을 때 조용히 /issues 로 접히지 않게** 하는
         # 선등재다(허용목록 한 줄이고, 정확 일치라 표면을 안 넓힌다).
         "/live",
         # 맡길 거리(이슈 #1228) — 정리하러·나중에·열기가 돌아오는 자리
         "/delegate",
         # 할 일(이슈 #1478) — 카드의 이슈 링크가 `?back=/todos` 를 싣는다
         "/todos",
         # 막힌 이슈(이슈 #20795) — 단추의 폼과 제목 링크가 싣는다
         "/issues/stuck",
         # 저장소(이슈 #20028) — 거기서 만든 이슈의 뒤로
         "/repos")

# 출처 링크 허용 접두 — esc 는 속성 탈출을 막지만 `javascript:` 는 못 막고, 이
# DB 는 cron·Claude 세션도 써서 유입 경로가 없어도 값싼 방어다. 내부 경로("/")에
# 더해 assist.gmail_link 가 메일→이슈 등록 때 심는 Gmail 검색 딥링크(메일
# 원문에서 답장하기)를 허용한다.
_LINK_PREFIXES = ("/", "https://mail.google.com/")


def safe_back(raw):
    """`back` 접기 — BACKS 밖은 오픈 리다이렉트라 목록으로 접는다.

    querystring 은 **경로가 BACKS 그대로일 때만** 허용한다(이슈 #189 8항 —
    달력 완료/재개 토글이 `/plan?view=week&off=2` 로 돌아와야 창이
    유지된다). 경로가 통째로 BACKS 안이면 상대 경로가 보장되고("//host" 는
    경로 자체가 달라 안 통과), 쿼리는 문자 집합으로 조인다 — 값의 뜻은
    받는 화면이 어차피 정규화한다(view_of·off_int·sources_of)."""
    if raw in BACKS:
        return raw
    path, sep, qs = (raw or "").partition("?")
    if sep and path in BACKS and re.fullmatch(r"[A-Za-z0-9=&,%._-]*", qs):
        # 없앤 상태별 목록의 주소면 새 자리로 바꿔 돌려준다(이슈 #20619 작업 7) — 착지가 두 번 튀지 않게 `GET /issues` 와 같은 표를 쓴다
        return (oldissues.new_loc(qs) if path == "/issues" else None) or raw
    return "/issues"


def detail_loc(iid, back, edit=False):
    """이 이슈 상세로 돌아가는 302 목적지. `back` 을 상세 URL 에 실어야
    거기서 다시 누른 저장·[다음으로]가 원래 화면으로 돌아간다(이슈 #36의
    규칙 — handle_log 가 쓰던 식을 저장-후-머무르기와 함께 쓰려고 뽑았다).
    `back` 은 부르는 쪽이 이미 safe_back 을 지난 값이다.

    edit=True 면 편집 pane 을 편 채로 연다 — '저장하고 계속'이 닫힌 화면으로
    돌려보내면 한 이슈를 두세 번 고칠 때마다 편집을 다시 열어야 한다(이슈
    #64 1항이 목록 튕김을 없앤 것과 같은 이유)."""
    parts = []
    if back != "/issues":
        # 값 인코딩(독립 리뷰 Minor) — safe_back 이 쿼리 실린 back 을
        # 통과시키게 된 뒤로, 맨값 삽입이면 back 안의 &off=… 가 상세 URL 의
        # 최상위 파라미터로 쪼개져 창이 조용히 유실된다. 무쿼리 back 은
        # quote 가 원문 그대로라 기존 호출 전부 불변.
        parts.append("back=" + urllib.parse.quote(back, safe="/"))
    if edit:
        parts.append("edit=1")
    return f"/issues/{iid}" + ("?" + "&".join(parts) if parts else "")


def _f(form, key, default=""):
    return (form.get(key) or [default])[0]


def _norm_text(text):
    """브라우저 제출 개행 정규화(CRLF/CR → LF). textarea 는 개행을 CRLF 로
    직렬화하므로(projects.norm_brief 와 같은 함정) 저장·비교 전에 이걸
    지나야 한다 — 안 지나면 저장본과 같은 글이 '다르다'가 된다."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def _prompt_digest(text):
    """발사 폼 프롬프트 칸의 지문(이슈 #847). 카드가 그린 전문과 제출된 글을 같은
    정규화(개행 LF·앞뒤 공백 제거)를 거쳐 견주려고 둔다."""
    return hashlib.sha256(_norm_text(text).strip().encode("utf-8")).hexdigest()


def _db_fail(e):
    """DB 실패를 화면으로 낸다.

    이걸 안 하면 `do_POST` 의 blanket except 가 500 '내부 오류'로 접어, 폰에서 친
    입력이 302 도 없이 사라진다 — 저장이 안 됐다는 사실조차 안 보인다. 락(다른
    writer 가 쥐고 있음)·디스크 참·권한 어긋남이 전부 여기로 온다(리뷰 I3)."""
    return 200, ui.page("이슈",
                        ui.alert("저장하지 못했다",
                                 str(e) or e.__class__.__name__,
                                 "다시 시도해라 — 아무것도 바뀌지 않았다.")
                        + f'<p class="meta"><a href="{ui.base()}/issues">← 목록으로</a></p>',
                        active="/issues"), ""


def _back_card(iid, href="", label=""):
    """경고 페이지가 막다른 길이 되면 안 된다 — 폰에선 하단 nav 로만 빠져나온다.
    ui.alert 는 본문을 esc 하므로 링크는 alert 밖의 글 링크 한 줄로 붙인다(이슈 #1180 — 단추가 아니다).

    원래 handle_update 안의 지역 함수였다 — 발사 핸들러(handle_session_launch)도
    같은 모양의 경고 페이지를 그려야 해서 모듈 레벨로 올렸다(동작 불변).

    `href`/`label` 은 인박스 문(이슈 #354 코드리뷰 Critical-3)용이다 — 조각은
    `/issues` 목록에 없으므로 "이 이슈로 돌아가기"가 조각에겐 거짓말이다."""
    return (f'<p class="meta"><a href="{ui.addr(ui.esc(href or f"/issues/{iid}"))}">'
            f'← {ui.esc(label or "이 이슈로 돌아가기")}</a></p>')


def _team_locked_fail(iid, e):
    """팀 이슈의 서버에 간 기록을 지우거나 고치려 했다(`tracker.TeamRecordLocked`, 이슈 #2294 판 C 3.3) — 400 과 그 글.
    거절은 쓰기 전에 오므로 아무것도 바뀌지 않았다. 단추는 상세가 그리지 않으니 옛 화면·다른 탭에서 온 요청이다."""
    return 400, ui.page("이슈", ui.alert("바꾸지 않았다", str(e), "팀 서버에 지우기가 없다 — 아무것도 바뀌지 않았다.")
                        + _back_card(iid), active="/issues"), ""


def _pill_for(row, word=""):
    """저장된 상태의 알약 — `word` 는 상태 이름 대신 쓸 낱말이다(색은 상태 그대로)."""
    kind = {"open": "idle", "doing": "warn", "hold": "idle", "done": "ok"}
    return ui.pill(kind.get(row["state"], "idle"),
                   word or tracker.STATE_LABEL.get(row["state"], row["state"]))


def _src_frag(row):
    """머리 카드 등록·수정 줄 뒤에 붙는 ` · 출처 …` 조각(이슈 #619).

    **줄을 새로 만들지 않는다** — 옛 `source_url` 출처 줄까지 이 조각이
    흡수해 한 줄로 낸다. 둘은 묻는 것이 다르다: `src_*` 는 *어느 경로로
    만들었나*, `source`/`source_url` 은 *무엇에서 땄나*(원본 링크)다. 그래서
    라벨도 「출처」와 「원본」으로 가른다 — 한 줄에 같은 이름 둘은 못 읽는다.

    세션 배지 링크는 세션 제공자(`sessionref`)가 id8 을 **푼 뒤에만** 건다(id8 을
    URL 에 그대로 박으면 404 가 200+에러페이지로 마스킹된다). 제공자가 없으면 링크 없는 배지다."""
    kind = (row["src_kind"] if "src_kind" in row.keys() else "") or ""
    detail = (row["src_detail"] if "src_detail" in row.keys() else "") or ""
    sid8 = (row["src_session"] if "src_session" in row.keys() else "") or ""
    if not kind:
        # 옛 행(이 판 이전 554건). 소급 복원은 판 밖이라 '모른다'고 적는다 —
        # 빈칸으로 두면 '출처 없음'(=직접 호출)과 구분이 안 된다.
        # 아이콘을 안 붙인다 — 폰트 subset(`assets/msr-icons.txt` 92자)에
        # `help` 가 없어 이름이 글자 그대로 뜬다(그물 `test_icons`). `warning`
        # 은 있지만 옛 행은 사각이 아니라 **모르는 것**이라 어휘가 틀린다.
        body = '미상(소급 안 함)'
    else:
        label = tracker.SRC_LABEL.get(kind, kind)
        if sid8:
            label = f"{label} {sid8}"
        badge = ui.pill("warn" if kind in tracker.SRC_BLIND else "idle", label,
                        ic="warning" if kind in tracker.SRC_BLIND else "")
        provider = sessionref.get()
        href = provider.href(provider.resolve_ref(sid8)) if sid8 else ""
        if href:
            badge = (f'<a href="{ui.addr(ui.esc(href))}"'
                     + ui.tip("이 이슈를 만든 대화로 간다") + f'>{badge}</a>')
        body = badge + (f' {ui.esc(detail)}' if detail else "")
    orig = ""
    if row["source_url"].startswith(_LINK_PREFIXES):
        orig = (f' · 원본 <a href="{ui.addr(ui.esc(row["source_url"]))}">'
                f'{ui.esc(row["source"])}</a>')
    return f" · 출처 {body}{orig}{_auto_frag(row)}{_origin_frag(row)}"


def _origin_frag(row):
    """「 · 온 곳 …」(이슈 #20856 설계 4.3) — 정리한 글에서 온 이슈의 메모와 녹음. 제공자 `issue_seed` 가 없거나 죽으면 빈 글이라
    상세 쪽은 그대로 선다. `href` 가 빈 글이면 지운 것이라 링크가 없다."""
    origin = plugin_registry.provider_method("issue_seed", "origin")
    if origin is None:
        return ""
    try:
        parts = [f'<a href="{ui.addr(ui.esc(o["href"]))}">{ui.esc(o["label"])}</a>' if o["href"] else ui.esc(o["label"])
                 for o in origin(row["id"])]
    except Exception as e:  # noqa: BLE001 — 예외 글에 메모 글이 섞일 수 있어 갈래 이름만 남긴다
        print(f"[issues] #{row['id']} 의 온 곳을 읽지 못했다 — {type(e).__name__}", file=sys.stderr)
        return ""
    return " · 온 곳 " + " · ".join(parts) if parts else ""


def _auto_frag(row):
    """출처 조각 끝 「 · 세션이 연 이슈 · #N 에서」(이슈 #20259 설계 4.4·판 C 판단 12) — 사람 쪽(`tracker.is_auto` 거짓)이면 빈 글.
    N 은 만든 세션이 일하던 이슈(`from_id`), 없으면 부모(`parent_id`) — 차례별 목록 꼬리의 「#N 에서」와 같은 번호다."""
    if not tracker.is_auto(row):
        return ""
    keys = row.keys()
    n = (row["from_id"] if "from_id" in keys else None) or (row["parent_id"] if "parent_id" in keys else None)
    at = f' · <a href="{ui.addr(f"/issues/{int(n)}")}">#{int(n)}</a> 에서' if n else ""
    return f" · 세션이 연 이슈{at}"


def _asker_slot(token, row, back, team_side, chain=None, work=None):
    """상세 ⋯ 판의 옮기기 줄 자리 — 팀 번호 이슈(`_team_side` 의 `people` 이 목록)만 비운다. 팀에 합류한 관제소는 개인 이슈에도
    「개인」 표지(`people` None)가 서니, 표지가 있다는 것만으로 비우면 합류한 관제소에서 줄이 늘 빠진다(판 C 사본 실측)."""
    if team_side and team_side.get("people") is not None:
        return ""
    return _asker_line(token, row, back, chain=chain, work=work)


def _asker_line(token, row, back, chain=None, work=None):
    """상세 ⋯ 판 끝 옮기기 줄(이슈 #20259 판 C 판단 12) — 「내 목록으로」 또는 「세션이 연 이슈로」, 그 이슈를 진 목록 행째(`chain=1`, `handle_asker`).
    오른쪽 덧글은 차례별 목록 행이 어떻게 바뀌나다(이슈 #20413 — 행은 제 구획에 그대로 서고 「세션이 연」 표기만 떼고 붙는다). 방향은 목록 행과 같은 잣대 — 그 행의 구성원(`chain` 은 계보 카드 행, `tracker.row_part`)이 모두 세션이 연 것일
    때만 「내 목록으로」다(`tracker.collapse_chains` 의 `_auto`). 섞인 행은 사람 쪽이니 이 이슈 하나가 세션이 연 것이어도
    「세션이 연 이슈로」다(판 C 리뷰 Minor 2). 출처 조각(`_auto_frag`)은 이 이슈 하나의 사실이라 따로 본다.
    work: 이 이슈의 일(`workspan.work_of`) — 닫혔는데 일이 안 끝난 처음 이슈는 제 행이라 구성원에서 뺀다(이슈 #20657, 누른 뒤의 `row_members` 와 같다)."""
    import flow_view
    first, today = workspan.brief_first(work) if work else None, tracker.today_str()
    alone = tracker.detached(chain, {first} if work and workspan.pill_word(work, first) else (), today) if chain else frozenset()
    auto = all(tracker.is_auto(m) for m in tracker.row_part(chain, row["id"], today, alone)) if chain else tracker.is_auto(row)
    where = "목록 제목 앞 표지를 뗀다" if auto else "목록 제목 앞에 표지를 붙인다"
    path = f"/issues/{int(row['id'])}/asker"
    return (f'<form class="id-mnext id-asker" action="{ui.addr(path)}" method="post">'
            + ui.hidden("token", token) + ui.hidden("back", back or "") + ui.hidden("to", "me" if auto else "auto")
            + ui.hidden("chain", "1")
            + f'<button type="submit" class="btn sm">{ui.icon("shortcut")} {flow_view.TO_ME if auto else flow_view.TO_AUTO}'
              f'<small>{where}</small></button></form>')


def _log_src_badge(e, rounds=None):
    """로그 줄 끝 배지(이슈 #619 7단계). 옛 줄(빈 `src_kind`)은 **아무것도 안
    찍는다** — 로그는 이슈보다 훨씬 많아, 모르는 줄마다 '미상' 을 달면 카드가
    그 말로 덮인다. 상세 머리 카드와 다르게 구는 이유가 그것이다.

    `direct`·`session` 은 경고 글리프를 얹는다(목록 사각 표식과 같은 어휘 —
    `tracker.SRC_BLIND` 한 자리를 둘이 읽는다).

    `rounds`({세션 id 앞 8자: 회차}, 상세의 출처 칸 — 이슈 #20621)를 주면 이 이슈의 세션이 남긴 줄은 「16회차」로 적고 세션 id 는 툴팁에
    둔다. 앞의 가운뎃점도 뺀다 — 칸이 따로다."""
    kind = (e.get("src_kind") or "") if hasattr(e, "get") else ""
    if not kind:
        return ""
    label = tracker.SRC_LABEL.get(kind, kind)
    sid8 = (e.get("src_session") or "")
    if sid8:
        label = f"{label} {sid8}"
    if rounds is not None:
        n = rounds.get(sid8)
        return ((f'<span class="srcdot">{ui.icon("warning")}</span> ' if kind in tracker.SRC_BLIND else "")
                + '<span class="logsrc" tabindex="0"' + ui.tip(" · ".join(x for x in (label if n else "", e.get("src_detail")) if x) or label)
                + f'>{ui.esc(f"{n}회차" if n else label)}</span>')
    mark = (f'<span class="srcdot">{ui.icon("warning")}</span> '
            if kind in tracker.SRC_BLIND else "")
    return (f' · <span class="logsrc" tabindex="0"'
            + ui.tip(e.get("src_detail") or label)
            + f'>{mark}{ui.esc(label)}</span>')


def _continue_summary(text):
    """`[잔여 본문]` 로그 줄의 접이 요약 한 줄(#760 SYS-E) — 태그 뒤 첫 글줄에서
    마크다운 기호(제목 `#`·굵게·코드·링크·글머리)를 걷는다. 이 줄은 인계문
    전문(평균 2K자, 최대 8K자)을 그대로 담아 로그 카드를 통째로 덮었다(#717 은
    로그 52K자 중 63%). 요약은 "무슨 인계였나"를 알아보는 손잡이일 뿐이고
    전문은 접이 안에 그대로 산다."""
    rest = text[len(CONTINUE_BODY_TAG):]
    first = next((ln.strip() for ln in rest.splitlines() if ln.strip()), "")
    return f"{CONTINUE_BODY_TAG} {_no_marks(first)}"


def _no_marks(s):
    """글 한 줄에서 마크다운 기호(제목 `#`·굵게·코드·링크·글머리)를 걷는다."""
    return projects._plain(re.sub(r'^#+\s*', '', s))


# 상세·목록 세로 길이(이슈 #802). 상세의 기록은 타임라인 하나가 새것 몇 줄만 펴고 나머지를 「이전 기록
# N건」으로 접는다(이슈 #1081·#20621 — 수와 규칙은 `timeline.TL_OPEN`). 목록은 대기 구획
# 상위 WAIT_FOLD_AFTER 건만 편다.
WAIT_FOLD_AFTER = 20
SESSIONS_SHOW = 3
# `[태그]` 로 시작하는 기계 기록은 한 줄로 얇게 그린다(로그의 95%, 2026-09-29
# tracker.db 실측 6,451/6,797건). 결정 물음과 답은 사람이 읽고 답할 글이라 제
# 모양을 둔다. 사람이 콘솔 폼에 쓴 글(src_kind=web)과 태그 없는 자유 문장도 같다.
LOG_TAG_RE = re.compile(r"\[[^\]\n]{1,24}\]")
LOG_KEEP_TAGS = ("[결정 필요]", "[결정]")


def _log_is_tagline(e):
    """이 로그 줄을 한 줄로 얇게 그리나(이슈 #802).

    `web` 은 브라우저에서 온 POST 전부다(console 이 CLI 헤더 없는 요청에 찍는다) —
    댓글 폼 글과 함께 콘솔 버튼이 남긴 줄(`[절단]` 등)도 여기 든다. 둘을 가를 표식이
    없어, 사람이 손댄 쪽을 제 모양으로 두는 편을 택했다. 인계문 전문(`[잔여 본문]`,
    2K~8K자)은 출처와 무관하게 접는다 — #760 SYS-E 가 무조건 접던 계약이다."""
    text = e["text"] or ""
    if text.startswith(CONTINUE_BODY_TAG):
        return True
    if not LOG_TAG_RE.match(text) or text.startswith(LOG_KEEP_TAGS):
        return False
    return (e.get("src_kind") or "") != "web"


def _log_edit_link(e, detail_url, word=False):
    """로그 한 줄의 고치기 연필(`?editlog=<id>#log<id>`) — 타임라인 로그 항목과 결정 물음 상자가 한 벌을 쓴다. `word` 면 글자 단추다(상세의 편 줄).
    아이콘은 `edit_note`(기록 쓰기)다 — `edit` 는 바로가기 「code-server」(코드 편집)가 쓴다(이슈 #1119, spec 1113 §4.7 4)."""
    sep = "&" if "?" in detail_url else "?"
    return (f'<a class="logedit" href="{ui.addr(ui.esc(detail_url + sep))}editlog={e["id"]}#log{e["id"]}"'
            + ("" if word else ' aria-label="기록 고치기"')
            + ui.tip("이 기록을 고치거나 지운다") + f'>{ui.icon("edit_note")}{" 기록 고치기" if word else ""}</a>')


@textlinks.drawn_by(textlinks.by_row, 0)
def _log_body(e, detail_url, *, locked=False, word=False):
    """로그 한 줄의 글 html — 전문(줄바꿈 보존), 출처 배지, 고치기 연필. 결정 물음 상자가 물음을 남긴
    로그를 펼 때 쓴다(`timeline._dec_q`) — 그 줄은 타임라인에 따로 서지 않으므로 고치기 길이 여기 있어야
    한다(이슈 #1081). `locked`(팀 이슈의 서버에 간 로그, 이슈 #2294 판 C 3.3)면 연필을 그리지 않는다."""
    return (f'{textlinks.esc(e["text"]).replace(chr(10), "<br>")}{_log_src_badge(e)} '
            + ("" if locked else _log_edit_link(e, detail_url, word)))


def _log_form(token, iid, back, detail_url, e):
    """로그 한 줄의 고치기 폼(`?editlog=`) — 저장은 edit, 삭제는 delete 로 간다. 빈 저장은 서버가
    거절한다(오탭 삭제 방지 — 지우려면 삭제 버튼을 명시로)."""
    form = (f'<form action="{ui.base()}/issues/{iid}/log/{e["id"]}/edit" method="post" data-draft="log-edit:{int(e["id"])}">'
            + ui.hidden("token", token) + ui.hidden("back", back)
            + f'<textarea name="text" rows="3">{ui.esc(e["text"])}</textarea>'
            + '<div class="btns end"><button type="submit" class="btn sm"'
            + ui.tip("이 기록을 고쳐 저장한다") + '>저장</button>'
            + f'<a class="btn sm ghost" href="{ui.addr(ui.esc(detail_url))}">취소</a></div></form>'
            + f'<form action="{ui.base()}/issues/{iid}/log/{e["id"]}/delete" '
              'method="post" onsubmit="return confirm(\'이 기록을 '
              '지울까요? 되돌릴 수 없습니다\')">'
            + ui.hidden("token", token) + ui.hidden("back", back)
            + '<div class="btns end"><button type="submit" class="btn sm danger"'
            + ui.tip("이 기록을 지운다 — 되돌릴 수 없다") + '>삭제</button></div></form>')
    return timeline.item("log", timeline.norm(e["at"]), "edit", form, cls="logform", attrs=f' id="log{e["id"]}"')


# 기계가 남긴 「잘 됐다」 줄을 말로(이슈 #20621) — 머리표 → (글의 앞부분, 바꿔 적을 글)
_RC0_WORDS = {"[push]": (re.compile(r"(\S+) → (\S+) — rc=0(?!\d)"), r"\1 저장소를 \2 에 올렸다"),
              "[배포]": (re.compile(r"(\S+) — rc=0(?!\d)"), r"\1 배포 끝남")}
_LINK_RE = re.compile(r"<a\b[^>]*>.*?</a>", re.S)


@textlinks.drawn_by(textlinks.by_row, 4)
def _log_row(token, iid, back, detail_url, e, editlog, *, locked=False, rounds=None):
    """상세 기록의 로그 한 줄(이슈 #20621, `timeline.line`) — 머리표는 대괄호 없이 흐리게, 글은 첫 글줄에서 마크다운 기호를 걷은 것이다. 저장된 글은
    그대로다. 사람이 쓴 글과 `[완료]` 는 두 줄까지 보인다(`.say`).

    펴면 말줄임이 풀리고, 전문은 줄의 글과 다를 때만 선다 — 같으면 글이 가리키는 링크만 따로 낸다(`summary` 안에는 링크를 두지 않는다). 행 id
    (`log<id>`)·고치기(`?editlog=`)·출처(이슈 #619)·`locked` 는 동작 판의 `_log_item` 과 같은 약속이다."""
    if editlog and e["id"] == editlog and not locked:
        return _log_form(token, iid, back, detail_url, e)
    import decisions as dmod   # 함수 안 — decisions 가 이 모듈을 함수 안에서 부른다
    text = dmod.log_line_text(e["text"] or "")
    m = LOG_TAG_RE.match(text)
    tag = m.group(0) if m else ""
    lines = [" ".join(ln.split()) for ln in text[len(tag):].splitlines() if ln.strip()]
    first = _no_marks(lines[0]) if lines else ""
    said = first
    icon, tone = timeline.log_mark(text)
    if tag in _RC0_WORDS and tone != "warn":
        rx, words = _RC0_WORDS[tag]
        hit = rx.match(first)
        if hit:
            said = hit.expand(words)
    full = textlinks.esc(text).replace("\n", "<br>")
    links = _LINK_RE.findall(full)
    if len(lines) > 1 or said != first or "](" in text:
        more = f"<div>{full}</div>"
    else:
        more = f'<p class="tlr-lk">{" · ".join(links)}</p>' if links else ""
    say = tag == "[완료]" or not _log_is_tagline(e)
    return timeline.line("log", e["at"], icon, (f'<span class="mut">{ui.esc(tag[1:-1])}</span> ' if tag else "") + ui.esc(said),
                         key=f'log{e["id"]}', tone=tone, cls="say" if say else "", attrs=f' id="log{e["id"]}"',
                         src=_log_src_badge(e, rounds or {}), full=more + ("" if locked else _log_edit_link(e, detail_url, True)))


@textlinks.drawn_by(textlinks.by_row, 4)
def _log_item(token, iid, back, detail_url, e, editlog, *, locked=False):
    """동작 판 세로선의 로그 항목 하나(이슈 #1081) — 종전 「댓글·결정 로그」 카드의 행을 옮겼다. 상세의 꼴은 `_log_row` 다.
    행 id(`log<id>`)·고치기 연필(`?editlog=`)·태그 줄 접기(이슈 #802)·출처 배지(이슈 #619)는 그대로다.
    기계 줄(태그 줄)은 작은 `sys` 항목이다. 시각은 줄 끝(`.w`)으로 옮겼다 — 세로선의 다른 사건과 같은
    자리다. `locked`(팀 이슈의 서버에 간 로그, 이슈 #2294 판 C 3.3)면 고치기·지우기가 거절되므로 연필도 편집
    폼도 그리지 않는다(`?editlog=` 로 와도 보통 줄로 낸다)."""
    if editlog and e["id"] == editlog and not locked:
        return _log_form(token, iid, back, detail_url, e)
    attrs = f' id="log{e["id"]}"'
    edit = "" if locked else _log_edit_link(e, detail_url)
    # `[결정]` 줄의 답 그림 경로 꼬리는 「— 답 그림 n장」으로만 보인다(이슈 #2403 판단 25 — 저장 글·고치기 폼은 그대로)
    import decisions as dmod   # 함수 안 — decisions 가 이 모듈을 함수 안에서 부른다
    text_html = textlinks.esc(dmod.log_line_text(e["text"])).replace("\n", "<br>")
    at = timeline.norm(e["at"])
    if _log_is_tagline(e):
        # 태그 줄은 한 줄이다(이슈 #802, 인계문 접이 #760 SYS-E 를 넓혔다) — 요약(말줄임)이 손잡이고
        # 펼치면 종전과 같은 전문이다. 출처 배지·시각은 요약 줄에 둔다: details 는 블록이라, 밖에 두면
        # 시각이 혼자 한 줄을 먹는다.
        tx = ('<details class="fold-inline"><summary>'
              f'<span class="tsum">{ui.esc(_tag_summary(e["text"]))}</span>'
              f'{_log_src_badge(e)}{timeline.when(e["at"])}</summary>'
              f'<div class="tfull">{text_html}</div></details>')
        return timeline.item("log", at, "label_outline", tx, cls="sys logtag", attrs=attrs, tail=edit)
    ans = (e["text"] or "").startswith("[결정]")
    return timeline.item("log", at, "check" if ans else "chat",
                         f'{text_html}{_log_src_badge(e)}{timeline.when(e["at"])}',
                         tone="ok" if ans else "", attrs=attrs, tail=edit)


def _tag_summary(text):
    """태그 줄의 접이 요약 — 첫 글줄. `[잔여 본문]` 은 인계문 전문이라 마크다운
    기호를 걷는 `_continue_summary` 를 쓴다."""
    if text.startswith(CONTINUE_BODY_TAG):
        return _continue_summary(text)
    return next((" ".join(ln.split()) for ln in text.splitlines() if ln.strip()), "")


STATE_TO = {"open": "열림으로", "doing": "진행으로", "hold": "보류로", "done": "완료로"}


def head_done(row, token, back="/issues"):
    """상세 머리 「완료」(이슈 #20074) — (단추 HTML, 경고 줄 HTML). 닫힌 이슈면 둘 다 빈 글.

    편집 폼을 열지 않고 머리에서 바로 닫는다. 길은 상태 폼(`/issues/<N>/state`) 하나라 닫기 전 경고·세션 거절이 그대로 서고,
    진단 줄의 닫기처럼 `web/diag.js` 가 받아(`data-dg`·`data-dg-do="close"`, 머리 표식 `data-dg-btn`) 진단 줄에
    「완료로 닫았다 · 취소」를 남긴다. 기술지원 이슈는 보통 「마무리」로 닫는다 — 막지 않고 경고 한 줄만 단다."""
    if row["state"] == "done":
        return "", ""
    import fieldstart  # 함수 안 — fieldstart 가 이 모듈을 싣는다(순환)
    import todos       # 같은 까닭으로 함수 안 — 경고 글은 할 일 화면 「완료」와 한 벌
    iid = int(row["id"])
    field = fieldstart.is_field(row)
    btn = (f'<span class="id-done" data-dg="{iid}" data-dg-btn>'
           f'<form action="{ui.base()}/issues/{iid}/state" method="post" data-dg-do="close">'
           f'{ui.hidden("token", token)}{ui.hidden("state", "done")}{ui.hidden("end", "완료")}'
           f'{ui.hidden("was", row["state"])}{ui.hidden("back", back)}'
           f'<button type="submit" class="btn ghost sm" data-pc data-pact="id-done" data-keep-label="risk"'
           + ui.tip(todos.FIELD_CLOSE_WARN if field else "이 이슈를 완료로 닫는다 — 닫은 자리에서 취소할 수 있다")
           + f'>{ui.icon("check_circle")} 완료로 닫기</button></form></span>')
    warn = f'<p class="meta id-done-w">{ui.icon("warning")} {ui.esc(todos.FIELD_CLOSE_WARN)}</p>' if field else ""
    return btn, warn


# 보관 기한 후보(일수, 사람이 읽는 말). 사용자 피드백 2026-09-21: 날짜 상자
# 하나로는 **그 날짜가 무슨 뜻인지 안 읽혔다**. 고르는 것은 「얼마나 뒤」이고
# 저장되는 것은 날짜다 — 둘을 한 줄에 같이 보여 준다(`1달 뒤 · 10/21`).
_ARCHIVE_PRESETS = ((7, "1주 뒤"), (14, "2주 뒤"), (30, "1달 뒤"),
                    (90, "3달 뒤"), (180, "6달 뒤"))


def _archive_default():
    """보관 기본 기한 — 오늘 + `tracker.ARCHIVE_DEFAULT_DAYS`(이슈 #712
    태스크 B). 미리 골라 두는 것이 요점이다: 한 번 눌러 끝나야 보관이
    판정을 **미루는 길**이 아니라 **끝내는 길**이 된다. 상수는 tracker 가
    갖는다 — 화면이 제 숫자를 들면 배치·큐가 보는 값과 갈린다."""
    return (_dt.date.today()
            + _dt.timedelta(days=tracker.ARCHIVE_DEFAULT_DAYS)).isoformat()


def _archive_options():
    """보관 기한 select 의 `<option>` 들. 기본값(`ARCHIVE_DEFAULT_DAYS`)이
    후보에 없으면 그 자리에 끼워 넣는다 — 상수를 바꿨는데 화면이 그 값을
    못 고르는 일이 없어야 한다."""
    today = _dt.date.today()
    days = sorted({d for d, _ in _ARCHIVE_PRESETS}
                  | {tracker.ARCHIVE_DEFAULT_DAYS})
    labels = dict(_ARCHIVE_PRESETS)
    out = ""
    for n in days:
        d = today + _dt.timedelta(days=n)
        lab = labels.get(n, f"{n}일 뒤")
        sel = " selected" if n == tracker.ARCHIVE_DEFAULT_DAYS else ""
        out += (f'<option value="{d.isoformat()}"{sel}>'
                f'{ui.esc(lab)} · {d.month}/{d.day}</option>')
    return out


def _team_hm(at, today):
    """머리 줄 시각 — 오늘이면 `HH:MM`, 아니면 `MM-DD HH:MM`. 비었으면 빈 글."""
    a = str(at or "")
    if len(a) < 16:
        return ""
    return a[11:16] if a[:10] == today else f"{a[5:10]} {a[11:16]}"


def team_text(st):
    """`teamsync.status` → 「맞춤 14:02 · 보낼 것 0」 — 이슈 목록 머리 줄과 상태 표시줄(이슈 #20109)이 같이 쓴다."""
    when = _team_hm(st["last_pull"], tracker.today_str())
    if st["state"] == "ok":
        head = f"맞춤 {when}" if when else "아직 맞춘 적 없음"
    else:
        head = st["state_label"] + (f" · 마지막 맞춤 {when}" if when else "")
    blocked = len(st["held"]) + sum(1 for p in st["pending"] if p["state"] == "held")
    return f"{head} · 보낼 것 {st['outbox']}" + (f" · 막힌 줄 {blocked}" if blocked else "")


def team_line(conn):
    """이슈 목록 머리 한 줄(이슈 #2294 판 C 3.8) — 「팀 서버 — 맞춤 14:02 · 보낼 것 0」, 누르면 `/team`. 합류하지 않았으면
    빈 글이고 `teamsync` 를 싣지 않는다(값싼 합류 판정이 먼저다). 끊김이 10분을 넘거나 막힌 줄이 있으면(`status` 의
    `warn`) 경고 갈래(`teamline warn`)다. 상태를 못 읽어도 목록은 선다 — 그 말을 경고 갈래로 낸다."""
    ts = tracker._teamsync(conn)
    if ts is None:
        return ""
    try:
        st = ts.status(conn)
    except sqlite3.Error as e:
        return (f'<a class="teamline warn" href="{ui.addr(ui.esc("/team"))}">{ui.icon("sync")} '
                f'{ui.esc("팀 서버 — 상태를 못 읽었다: " + _exc_line(e))}</a>')
    text = f"팀 서버 — {team_text(st)}"
    return (f'<a class="teamline{" warn" if st["warn"] else ""}" href="{ui.addr(ui.esc("/team"))}"{ui.tip("팀 동기화 상태 — /team")}>'
            f'{ui.icon("sync")} {ui.esc(text)}</a>')


def reserved_turns(conn, *, state=None, iid=None):
    """예약인 열린 이슈 {번호: 갈래(`chain_state.kind_of` 결과)} — 만든 순 보기가 저장된 상태에서 예약을 가르는 재료다(이슈 #20018).
    만든 순은 이슈마다 한 줄이라 사슬 대표가 아니라 이슈 자신의 갈래로 잰다. 끝난 이슈는 예약일 수 없어 안 잰다 —
    몇천 건 가운데 열린 것만 재고 나머지는 SQL 이 거른다. `state`·`iid` 는 잴 이슈를 좁힌다. 판정이 실패하면 빈 dict(저장된 상태로 선다)."""
    sql, args = "SELECT * FROM issue_task WHERE state<>'done'", []
    for col, val in (("state", state), ("id", iid)):
        if val is not None:
            sql += f" AND {col}=?"
            args.append(val)
    rows = _with_turns(conn, [dict(r) for r in conn.execute(sql, args)])
    return {r["id"]: r["_turn"] for r in rows if _is_resv(r)}


def _with_turns(conn, rows):
    """목록 행마다 사슬 갈래를 `_turn` 으로, 갈래가 예약인 것을 `_resv` 로 싣는다(이슈 #20018, `flow.mark_reserved`). 실패하면 싣지 않고 종전 상태 이름으로 선다(목록의 다른 일괄조회와 같은 격리 관용)."""
    import flow     # 함수 안 — 순환
    try:
        flow.mark_reserved(conn, rows)
    except sqlite3.Error as e:
        print(f"[issues] 목록 예약 판정 실패: {_exc_line(e)}", file=sys.stderr, flush=True)
    return rows


def _is_resv(r):
    return bool(r.get("_resv"))


# 한 이슈에 여러 세션이 붙어 있으면 이 순서로 하나만 보여 준다 — 사람이 볼
# 것은 "지금 내 차례인가"라, 돌고 있는 것보다 **막혀 있는 것**이 먼저다.
# 앞에 있는 값이 이긴다(대표 선택은 `min(..., key=index)`).
_LIVE_RANK = ("blocked", "working")


def _agent_live(a):
    """세션 목록 행이 지금 도는 세션인가 — 상태가 working·blocked 이고 프로세스(`pid`)가 있다. `claude agents` 는 막힌 채
    끝난 세션도 `pid` 없이 `blocked` 로 준다(CLI 2.1.340 실측, 이슈 #20150) — 상태만 보면 끝난 세션이 산 것으로 세인다."""
    return bool(a and a.get("pid") and a.get("state") in _LIVE_RANK)


def _agent_dead(a):
    """막힌 채 끝난 행인가(working·blocked 인데 `pid` 가 없다). `_agent_live` 의 반대가 아니다 — done 과 모르는 상태는 둘 다
    아니다(부르는 쪽이 종전대로 다룬다)."""
    return bool(a and not a.get("pid") and a.get("state") in _LIVE_RANK)


def _project_checks(projs, linked_ids):
    """프로젝트 체크박스 그룹. 프로젝트가 하나도 없으면 그룹 자체를 생략 —
    빈 제목만 있는 절이 폼을 늘리면 안 된다."""
    if not projs:
        return ""
    boxes = "".join(
        '<label style="display:block;margin:2px 0">'
        f'<input type="checkbox" name="project_ids" value="{p["id"]}"'
        f'{" checked" if p["id"] in linked_ids else ""}> '
        f'{ui.esc(p["name"])}</label>'
        for p in projs)
    return f'<p class="meta">프로젝트</p>{boxes}'


def _milestone_checks(ms, linked_ids):
    """일정(마일스톤) 체크박스 그룹(이슈 #36) — 후보는 **연결된 프로젝트의
    일정만**(tracker.milestones_for_issue_form). 후보가 없으면 그룹 생략:
    프로젝트를 아직 안 붙인 이슈에 빈 제목만 뜨면 폼만 길어진다
    (_project_checks 와 같은 논거).

    프로젝트가 둘 이상이면 이름이 겹칠 수 있어 라벨에 프로젝트명을 병기한다."""
    if not ms:
        return ""
    multi = len({m["project_id"] for m in ms}) > 1
    boxes = "".join(
        '<label style="display:block;margin:2px 0">'
        f'<input type="checkbox" name="milestone_ids" value="{m["id"]}"'
        f'{" checked" if m["id"] in linked_ids else ""}> '
        + (f'{ui.esc(m["project_name"])} · ' if multi else "")
        + f'{ui.esc(m["label"])} <span class="meta">{ui.esc(m["due"])}</span>'
          '</label>'
        for m in ms)
    return f'<p class="meta">일정</p>{boxes}'


def _fld(label, inner):
    """라벨 달린 입력 한 칸(이슈 #70 5항) — .formrow 안에서 두 칸씩 선다."""
    return (f'<div class="field"><span class="flabel">{ui.esc(label)}</span>'
            f'{inner}</div>')


def _frow(*cells):
    return f'<div class="formrow">{"".join(cells)}</div>'


def _plain_note(row):
    """일반 대화(이슈 #20544)의 번호로 연 상세 맨 위 한 줄 — 이슈가 아니라 대화라는 표시와 대화로 가는 길. 이슈면 빈 글."""
    if not tracker.is_chat(row):
        return ""
    path = f"{plainchat.PATH}/{int(row['id'])}"       # 안쪽 따옴표가 겹치면 3.11 이 못 읽는다 — 변수로 뺀다
    return (f'<div class="scforeign" role="note">{ui.icon("chat_bubble")}<span class="pkt"><b>{plainchat.NAME}</b> · 이슈가 아니다. '
            f'이슈 목록에 서지 않는다.</span><a class="btn ghost" href="{ui.base()}{path}">대화 열기</a></div>')


def _kind_opts(kind):
    """부류 선택지 — 일반 대화(이슈 #20544)는 「대화」 하나뿐이다. 이슈로 바꾸는 것은 대화 면의 「이슈로 바꾸기」가 한다."""
    if kind == tracker.CHAT_KIND:
        return [(kind, plainchat.NAME)]
    return [(k, tracker.KIND_LABEL[k]) for k in tracker.TASK_KINDS]


def _preset_options(names, ok, stored, what):
    """「다음 발사」 칸의 보기. 저장값은 목록에 없어도 늘 넣는다 — 없으면 select 가 「정하지 않음」으로 서서 다른 칸을 저장할 때 값이
    지워진다. `ok` 가 거짓인 저장값(플러그인이 꺼졌거나 그 모델을 돌릴 서버가 쉰다)은 지금 못 쓴다고 적는다."""
    return with_stored([(v, v) for v in names], ok, stored, what)


def with_stored(options, ok, stored, what):
    """보기 `[(값, 글)]` 에 지금 값 `stored` 를 없으면 넣고, `ok` 가 거짓이면 지금 못 쓴다고 적는다. 빈 값과 「-」(지정 안 함)는 그대로 둔다."""
    options = list(options)
    if stored in ("", "-", None):
        return options
    if stored not in [v for v, _label in options]:
        options.append((stored, stored))
    return options if ok(stored) else [(v, f"{label} (지금 못 쓰는 {what})" if v == stored else label) for v, label in options]


def _select(name, options, current, attrs="", *, grouped=False):
    """`grouped` 는 모델 칸 — 구동기를 둘 다 켰으면 구동기마다 묶인다(`driver.option_groups`)."""
    opts = ui.option_tags(driver.option_groups(options, driver.group_owners()) if grouped else [("", options)], current)
    return f'<select name="{ui.esc(name)}"{attrs}>{opts}</select>'


# share.py 가 회의록 공유용으로 이미 people.json 을 읽지만(people_load), 여기서
# 새로 든다 — issues 가 share 를 끌어오면 "요청 접수"와 "회의록 공유"라는 별개
# 기능 영역이 모듈 경계로 엮인다. 4줄짜리 중복이 그 결합보다 싸다.
PEOPLE_PATH = wdhome.path("people.json")


def _people_names():
    """people.json({"이름": "email"}) 의 키 목록. 파일 없음/파손은 조용히 빈 목록 —
    요청자 datalist 후보일 뿐이라 실패해도 입력 자체(자유 텍스트)는 막지 않는다."""
    try:
        with open(PEOPLE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return list(d) if isinstance(d, dict) else []
    except (OSError, ValueError):
        return []


def _req_names(conn):
    """요청자 datalist 후보 — 이미 쓰인 요청자 ∪ people.json 이름(중복 제거·정렬)."""
    used = {r["requester"] for r in
            conn.execute("SELECT DISTINCT requester FROM issue_task WHERE requester<>''")}
    return sorted(used | set(_people_names()))


# 발사 옵션 상수·parse_ctx 는 이슈 #240 C2 로 `defaults` 에 산다(설정 레지스트리
# SOT). 여기 이름은 **재수출**이다 — 기존 호출자·테스트(`issues.SESSION_MODELS`,
# `issues.parse_ctx`, `issues.CTX_DEFAULT`)가 그 경로를 보고, batch 도 issues 를
# 통해 쓴다. 값을 여기서 다시 정의하지 마라(select 옵션·서버 검증·/settings 가
# 갈린다).
SESSION_MODEL_OPTIONS = defaults.SESSION_MODEL_OPTIONS
SESSION_MODELS = defaults.SESSION_MODELS
SESSION_EFFORT_OPTIONS = defaults.SESSION_EFFORT_OPTIONS
SESSION_EFFORTS = defaults.SESSION_EFFORTS
SESSION_PERM_OPTIONS = defaults.SESSION_PERM_OPTIONS
SESSION_PERM_MODES = defaults.SESSION_PERM_MODES
SESSION_MODE_OPTIONS = defaults.SESSION_MODE_OPTIONS
SESSION_MODES = defaults.SESSION_MODES


def _launch_ok(key, value, conn=None):
    """`key`(`model`·`effort`)의 `value` 를 발사에 그대로 싣나 — Claude 의 목록이거나, 실린 다른 구동기가 받는 값이다(이슈 #20632,
    `driver.fit` 이 띄우는 구동기에 마저 맞춘다). 설정 `driver.on` 이 claude 하나면 다른 구동기의 값은 안 받는다 — 부르는 쪽이 설정
    기본으로 떨어진다. 「둘 다」인데 그 모델의 구동기가 실리지 않았으면 그대로 싣는다 — 설정 기본으로 바꾸면 다른 구동기로 떠서, 발사가
    거절하게 둔다(`driver.homeless`)."""
    claude, ok = (SESSION_MODELS, driver.model_ok) if key == "model" else (SESSION_EFFORTS, driver.effort_ok)
    return value in claude or bool(value and ok(value) and driver.enabled(conn) != (driver.CLAUDE,)) or \
        bool(value and key == "model" and driver.homeless(value, conn))


def _form_options(options, names):
    """발사 폼의 보기 — 규칙은 설정 칸과 같다(`defaults.form_options`)."""
    return defaults.form_options(options, names)


def _launch_selects(model, effort):
    """발사 폼의 (모델, effort) 고르기 — 처음 값은 지금 띄우면 실제로 쓸 값이다(`driver.launch_values`). 그 값이 보기에 없으면
    「다음 발사」 칸처럼 넣고 지금 못 쓴다고 적는다(`_preset_options`). `data-mp-*` 는 둘을 짝짓는 표지다(`web/modelpick.js`)."""
    model, effort = (v or "-" for v in driver.launch_values(model, effort))

    def one(name, options, names, ok, value, what):
        options = with_stored(_form_options(options, names), ok, value, what)
        return _select(name, options, value, f' data-mp-{name}="launch" data-mp-use="session"', grouped=name == "model")
    return (one("model", SESSION_MODEL_OPTIONS, driver.model_names(), driver.model_usable, model, "모델"),
            one("effort", SESSION_EFFORT_OPTIONS, driver.effort_names(), driver.effort_ok, effort, "effort"))


CTX_CHOICES = defaults.CTX_CHOICES
CTX_DEFAULT = defaults.CTX_DEFAULT
parse_ctx = defaults.parse_ctx

# 자동 이어발사 폭주 백스톱 — 사슬이 이 길이에 닿으면 후속 이슈는 등록만 하고
# 발사는 사람에게 넘긴다. 세션이 매번 잔여를 만들면 발사가 끝없이 이어질 수
# 있는데, 그 상한을 세션의 선의에 맡기지 않는다. 세션 전에 합격선을 박아 미리 등록한
# 판은 세지 않는다(이슈 #1182, `_backstop_chain_len`).
MAX_AUTO_CHAIN = 12

# 회차 백스톱이 걸린 자리의 이슈 로그 머리(이슈 #1779 D5) — 판 3 의 매일 점검이 이 글자로 센다.
BACKSTOP_TAG = "[이어가기 백스톱]"


def last_landing_at(conn, iid: int) -> str:
    """이 이슈 머지 요청 중 착지한 것(`state='merged'`)의 `updated` 최댓값, 없으면 "".

    `updated` 와 `issue_session.created` 는 둘 다 `tracker._now()` 꼴(로컬·초 단위·오프셋 없음)이다 —
    붙인 세션의 `created` 도 `claude_run._local_iso` 가 같은 꼴로 맞춘다. 그래서 글자 비교가 곧 시각 비교다."""
    row = conn.execute(
        "SELECT MAX(updated) AS at FROM merge_request WHERE issue_id=? AND state='merged'",
        (int(iid),)).fetchone()
    return (row["at"] if row is not None else "") or ""


def rounds_since_landing(conn, iid: int) -> int:
    """회차 백스톱이 세는 회차 수(이슈 #1779 D5) — 마지막 머지 착지 **뒤에**(같은 초 포함) 시작한 이 이슈의 세션 행 수.
    결정 답 재개로 뜬 행(`launch_by='answer'`)은 빼고 센다(이슈 #20076).

    같은 초를 넣는 까닭: 착지 깨우기(`batch._resume_self`)는 착지와 같은 틱에 다음 회차를 띄우므로 그 회차가 착지와 같은
    초에 찍힌다. 엄격한 `>` 면 그 회차를 안 세 백스톱이 지키는 바로 그 길에서 한 회차 늦게 선다. 착지 앞 같은 초의 회차를
    한 번 더 세는 쪽으로 틀린다.

    머지는 진전이다. 판을 여럿 머지하며 한 이슈로 가는 트랙을 이슈 평생의 회차로 세면 진전하는 트랙도
    `MAX_AUTO_CHAIN` 에 걸린다. 진전 없이 도는 폭주는 여전히 12 에서 선다. 출처(발사·수리·붙이기)는 가리지
    않는다 — 종전 셈(`sessions_for` 전부)과 같다. 착지가 한 번도 없으면 전부 센다.

    결정 답 회차를 빼는 까닭: 사람이 결정에 답해서 뜬 회차는 사람 손이 낀 입력이라, 사람 없이 도는 폭주를 막는 백스톱의
    대상이 아니다(결정 20073.1, 12-08). #2438 은 백스톱 전 12회차 중 하나가 결정 답 회차였다. 판별은 발사 행의 칸
    (`issue_session.launch_by`)이지 `[결정 재개]` 로그와 시각 맞추기가 아니다. 이 칸 전에 뜬 옛 행은 빈 값이라 종전대로
    센다. 응답 줄·로그 줄·알림 되풀이 막기 키(`backstop_skip`)는 모두 이 수를 받는다."""
    since = last_landing_at(conn, iid)
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM issue_session WHERE issue_id=? AND created>=? AND launch_by<>'answer'",
        (int(iid), since)).fetchone()
    return int(row["n"])


def backstop_skip(conn, iid: int, n: int) -> str:
    """회차 백스톱에 걸렸다 — 이슈 로그에 한 줄을 남기고 응답 줄을 돌려준다(이슈 #1779 D5).

    응답에만 실으면 사람이 그 응답을 안 본 날 아무 흔적이 없다. 로그 줄은 판 3 매일 점검이 센다.

    로그 줄만으로는 사람에게 안 닿는다 — #2438 은 세션이 쉬는 채 세 시간 서 있었고 아무도 몰랐다(이슈 #20073). 그래서
    「내가 할 일」 종류(`launch_blocked`, 통지 아님) 알림을 한 번 보낸다. 되풀이 막기는 (이슈, 마지막 착지, 회차 수)다 —
    머지 깨우기가 같은 회차로 다시 걸려도 한 번이고, 사람이 한 회차를 더 띄운 뒤 그 회차가 또 걸리면 다시 알린다.
    조용시간에 걸리면 조용시간 묶음(`quiet_digest`)이 아침에 싣는다. 몰림(`burst`)은 건너뛴다 — 바로 앞 결정 재개 알림과
    같은 이슈지만 「사람이 띄워야 한다」는 다른 소식이다. 재알림 간격(`backoff`)도 건너뛴다 — 사람이 다음 회차를 띄우자마자
    그 회차가 또 걸리면 60분 간격에 막혀 폰에 안 간다(독립 확인 지적). 회차 수가 키라 알림 사이에 늘 사람의 발사가 끼어
    쌓일 수 없다. 알림 실패가 백스톱 응답을 막지 않는다."""
    tracker.add_log(conn, iid, f"{BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 {n}회 — 발사 안 함(발사는 관제소에서)")
    try:
        row = tracker.get(conn, iid) or {}
        notify.emit("launch_blocked",
                    f"⛔ 회차 백스톱: #{iid} {row.get('title') or ''}".rstrip(),
                    body=(f"마지막 머지 착지 뒤 회차가 {n}회라 자동 발사를 멈췄다(상한 {MAX_AUTO_CHAIN}, 결정 답으로 뜬 회차는 "
                          "빼고 센다). "
                          "세션은 사람을 기다린다 — 이슈 화면에서 이어 띄운다."),
                    url=f"{OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, tags=["no_entry"],
                    dedup=f"backstop:{iid}:{last_landing_at(conn, iid) or '-'}:{n}", burst=False, backoff=False,
                    lane="alert", about="", gist=f"마지막 머지 뒤 회차 {n}회 — 자동 발사를 멈췄다")
    except Exception:  # noqa: BLE001 — 알림 실패가 백스톱 응답을 막으면 안 된다
        pass
    return f"launch-skipped: 회차가 {n}회 — 폭주 백스톱(발사는 관제소에서)"


def _preregistered(conn, row):
    """세션이 뜨기 전에 합격선이 박힌 판인가(이슈 #1182) — 합격선을 박은 세션 id(8자, 모르면 "")
    또는 None. 폭주 백스톱이 세지 않는 판의 **후보**다 — 최종 판정은 `_backstop_chain_len` 의
    한 단계 규칙까지 거친다.

    사람이 범위를 정해 미리 등록한 사슬(예: #1151 뒤 #1152~#1165 14판)은 「세션이 잔여를 만들어
    발사가 끝없이 잇는」 백스톱의 대상이 아니다. 판별은 합격선 기록 로그(`SCOPE_LOG`)의 첫 시각이
    그 이슈의 첫 세션보다 **앞선다**(세션이 아직 없으면 로그가 있기만 하면)이다. 둘 다 본다:
    · 본문 마커만 보면 부모 본문을 `--body-file` 로 베낀 후속이 마커를 달고 와서 샌다 — 로그가 있어야 한다.
    · 로그만 보면 회차 세션이 착수 때 자기 이슈에 박는 합격선이 다 걸린다 — 세션보다 앞서야 한다.
    split 판(`issue-split`)은 합격선 대신 착수 문단을 받아 로그가 없다 — 종전대로 센다.
    시각은 초 단위라 같은 초는 앞선 것으로 치지 않는다(동률이면 센다 — 그물 쪽으로 기운다)."""
    if not has_scope(row.get("body")):
        return None
    first = conn.execute(
        "SELECT at, src_session FROM issue_log WHERE issue_id=? AND text=?"
        " ORDER BY at, id LIMIT 1", (row["id"], SCOPE_LOG)).fetchone()
    if first is None:
        return None
    first_sess = conn.execute(
        "SELECT MIN(created) FROM issue_session WHERE issue_id=?",
        (row["id"],)).fetchone()[0]
    if first_sess is not None and not first["at"] < first_sess:
        return None
    return first["src_session"] or ""


def _backstop_chain_len(conn, iid):
    """폭주 백스톱이 세는 사슬 길이 — (센 판 수, 뺀 미리 등록 판 수).

    `tracker.chain_of` 는 뿌리부터 트리 전체(아직 안 뜬 미래 판 포함)를 준다. 그중 미리 등록한
    판만 뺀다 — 세션이 만든 합격선 없는 후속(issue-followup·handoff·split)은 그대로 세어 12단에서
    막힌다.

    **한 단계 규칙**(독립 리뷰 I1): 후보(`_preregistered`)라도 합격선을 박은 세션이 같은 트리의
    다른 후보 판에 붙은 세션이면 센다. 판 세션이 자식을 만들고 곧바로 `issue-scope` 를 박는 일을
    되풀이하면 그 자식들은 모두 「세션 전 합격선」이라 판별만으로는 백스톱이 통째로 꺼진다. 트리
    밖 세션(실측: #1141 회차가 #1151 사슬을 등록)이나 미리 등록이 아닌 판의 세션(설계 이슈 회차)이
    등록한 판은 그대로 뺀다. 박은 세션을 모르는 로그(옛 행·사람 터미널)도 뺀다.

    임시 조수 이슈(이슈 #20111 판 3)는 사슬에서 아예 빼고 센다 — 조수 이슈 밑에 부탁마다 하나씩 쌓이는 자식이라 판이 아니다.
    세면 임시 조수 열한 개 뒤로 조수의 결정 답 재개가 백스톱에 걸린다."""
    rows = [r for r in tracker.chain_of(conn, iid) if not secretary_ledger.is_temp(r)]
    cands = {}
    for r in rows:
        src = _preregistered(conn, r)
        if src is not None:
            cands[r["id"]] = src
    prereg = 0
    for cid, src in cands.items():
        others = [k for k in cands if k != cid]
        if src and others and conn.execute(
                "SELECT 1 FROM issue_session WHERE issue_id IN (%s)"
                " AND (bg_id=? OR substr(claude_sid,1,8)=?) LIMIT 1"
                % ",".join("?" * len(others)), (*others, src, src)).fetchone():
            continue
        prereg += 1
    return len(rows) - prereg, prereg


# 판 밖 발견 즉시 발사 규칙(이슈 #768 spec §4·§9) — 「해 봐」 방향(do) 꼬리 세 갈래(next_pan·scope·기본)의
# 「## 판 밖 발견」 절에 싣는다. 조사·설계 꼬리는 「후속 이슈도 등록하지 마라」라 싣지 않는다. 문구의 넷은 룰 SOT
# (`~/.claude/notes/task-boundary.md` 「판 안·판 밖 판정」 1)과 같은 조건이다. 「당신이 할 일」로 묻지 말라는 까닭은
# 그 물음이 결정 화면에 안 떠 이슈가 닫히면 묻히기 때문이다(diff-report 가 그런 --next 를 거절한다, 이슈 #1473).
# 「등록」 답의 처리 줄은 닫기가 본다(이슈 #1609). 결정 보기는 넷이고 이어서 처리하는 둘(이 판에서 고친다 · 등록하고
# 머지 뒤 띄운다)을 앞에 둔다 — 「등록」만 있던 때 등록한 37건 중 10건이 세션 없이 1~5일 묵었다(이슈 #1795). 보기 이름은
# diff-report 거절문·session-report SKILL.md 와 글자 그대로 같다(그물 `tests/test_issue1795.py`). 「머지 뒤 띄운다」를
# `issue-followup --wait-merge` 자식으로 걸지 않고 `--dep`+`wait:merge` 독립 이슈로 거는 것은, 자식이면 부모 다음
# 회차가 그 이슈를 「다음 판」으로 읽고 부모의 미응답 결정이 그리로 이월되기 때문이다(#768 설계서의 부작용).
# 긴 명령 꼴(`issue-ask --register` 전체 칸, 보기마다 처리 명령)은 session-report ⑤ 가 정본이다(이슈 #20344 — 발사문은
# 매 요청 읽히는 고정 머리라 조건·이름·기본값 규칙만 남겼다). 보기 이름 넷과 기본값 규칙은 서버가 검사하지 않아 남긴다.
# 답의 처리 줄 bullet 은 판 밖 발사 세션 글(`_SPAWN_FORBID`)도 같이 싣는다 — 두 벌로 적으면 한쪽만 고친 날 갈린다.
_REGISTER_HANDLING = (
    '- 답대로 처리하고 `{wd_bin}/issue-log <이슈> "[판 밖 등록 처리] <이슈>.<결정 번호> → <결과>"` 를 남긴다'
    '(위임 처분 「이어서」도 — 결정 번호는 issue-dispose 가 찍는다). 보기마다 할 일은 `watchdog:session-report` ⑤ 다. '
    '처리 줄 없는 「이 판에서」·「등록」 답이 있으면 닫기가 거절한다.\n')
# 판 밖 위임 처분 규칙(이슈 #1963 설계 6.1) — 판 밖 발사가 아닌 발견을 결정으로 묻기 전에 세션이 처분을 정해
# `issue-dispose` 로 남기게 한다. `_SPAWN_RULE`·`_SPAWN_FORBID` 가 함께 싣는다(판 밖 발사로 뜬 세션도 위임 처분은 쓴다 —
# 띄우지 않고 총량은 하루 상한이 막는다). 조각 세션 글(`_FRAG_SPAWN`)에는 싣지 않는다 — 조각의 발견은 이슈 조정자가 다룬다.
# 「등록만·기록만을 기본값으로 두면 묻힌다」는 아래 묻기 갈래의 말과 부딪히지 않는 근거(저녁 알림)를 글에 함께 적는다.
_DISPOSE_RULE = (
    '- 판 밖 발사가 아니고 되돌리기 어려운 것(DB 데이터·스키마, 고객 납품물, 공용 자원, 운영 배포, 보안·인증·비밀값)이 아니면 '
    '묻지 말고 위임 처분(칸은 `{wd_bin}/issue-dispose --help`)으로 정한다 — 저녁 알림 「세션이 정한 것」이 하루 한 번 사람에게 보여 묻히지 않는다.\n'
    '  「이어서」 S 이고 머지 큐 등록 전이면 `{wd_bin}/issue-dispose <이슈> 이어서 "<요지>" --why "<근거>"` 하고 이 브랜치에서 고친다.\n'
    '  「등록만」 그 밖의 기본(띄우지 않는다) — `{wd_bin}/issue-dispose <이슈> 등록만 "<제목>" --size <S|M|L> --body-file <본문.md> --why "<근거>"`.\n'
    '  「기록만」 열린 이슈가 이미 맡거나 고칠 것 없는 관찰일 때만 — `{wd_bin}/issue-dispose <이슈> 기록만 "<요지>" --why "<근거>"`.\n'
    '  거절되면(종료 코드 3) 아래 결정으로 묻는다 — 「같은 일」 거절이면 알려 준 번호로 「기록만」을 다시 부른다.\n')
_SPAWN_RULE = (
    '이 판 산출물이 아닌 결함·정리거리를 실측으로 판 밖이라 확인했을 때(명령 꼴 세부는 `watchdog:session-report` ⑤):\n'
    '- 아래 넷을 모두 만족하면 묻지 말고 등록과 발사를 한 번에 하라 — '
    '`{wd_bin}/issue-new "<제목>" --size S --body-file <본문.md> --now`. '
    '① 이 세션의 머지 전 변경에 기대지 않는다 ② 이 세션이 고치는 파일을 건드리지 않는다 '
    '③ 할지 말지·어떻게 할지 사람이 정할 것이 없다 ④ S 크기다. '
    '본문은 이 대화 없이 착수할 수 있게(경위·재현이나 근거·기대 결과·관련 파일·저장소 경로) 쓰고(주제가 다른 저장소면 `--repo <키>`), 발사한 번호는 종료 보고에 적어라.\n'
    + _DISPOSE_RULE +
    '- 되돌리기 어려운 것이거나 위임 처분이 거절되면 `{wd_bin}/issue-ask <이슈> --register …` 결정'
    '(제목 머리 `[판 밖 등록]`)으로 묻는다 — 리포트 「당신이 할 일」이나 대화로만 묻지 마라. 보기 넷은 '
    '「이 판에서 이어서 고친다」(머지 큐 등록 전만)·「후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다」·'
    '「후속 이슈로 등록만 해 둔다」·「기록만 남긴다」이고 기본값은 앞의 둘 중 하나다(뒤의 둘이면 답이 없을 때 묻힌다).\n'
    + _REGISTER_HANDLING)
# 판 장부가 있는 이슈의 「판 밖 발견」 절 맨 앞에만 싣는 줄(이슈 #1779 D8) — 같은 설계서·계획서의 판은 판 밖이 아니다.
# `_SPAWN_RULE` 에 넣지 않는 까닭: 그 글은 장부 없는 꼬리에도 실리고, 장부 없는 발사문은 바이트가 그대로여야 한다
# (그물 `tests/test_pan_prompt.py::test_no_ledger_tail_bytes_match_main_at_merge`).
_SPAWN_LEDGER_LINE = '- 같은 설계서·계획서의 판이면 같은 트랙이라 판 밖이 아니다 — 판 장부의 다음 판으로 잇는다.\n'
# `issue-new --now` 로 뜬 세션(이슈에 `판밖발사`·`요청발사` 태그)에는 규칙 대신 이 줄을 싣는다 —
# 연쇄 발사는 동시 상한으로 총량이 안 막혀 서버도 막는다(handle_spawn_api 의
# 재귀 금지). 서버는 등록을 되돌리지 않으므로 「해 봐도 무해하다」로 읽히지
# 않게 등록이 남는다는 사실까지 적는다. 기본값 「머지 뒤 바로 띄운다」를 막는 것도 같은 까닭이다(이슈 #1795).
_SPAWN_FORBID = (
    '- 이 세션은 `issue-new --now` 로 떴다 — `--now` 는 쓰지 마라(서버가 발사를 거절하고 등록만 남긴다).\n'
    + _DISPOSE_RULE +
    '- 되돌리기 어려운 것이거나 위임 처분이 거절되면 처분을 관제소 결정(`[판 밖 등록]` 결정, `{wd_bin}/issue-ask <이슈> --register …` — '
    '수치 칸 `--size`·`--spots`·`--impact`·`--basis` 를 함께 준다, 이슈 첫 결정이면 `--goal` 도)으로 물어라. 보기는 '
    '「이 판에서 이어서 고친다」·「후속 이슈로 등록하고 이 판 머지 뒤 바로 띄운다」·「후속 이슈로 등록만 해 둔다」·'
    '「기록만 남긴다」다. 기본값을 「머지 뒤 바로 띄운다」로 두지 마라 — 답 없이 흐르면 세션이 사람 없이 이어 뜬다.\n'
    + _REGISTER_HANDLING)
# 조각 세션(이슈 #841)에는 판 밖 발사 규칙 대신 이 줄을 싣는다 — 판 밖 발견은 조정자가
# 원장으로 다룬다. 조각이 스스로 발사하면 조정자가 모르는 세션이 생긴다.
_FRAG_SPAWN = (
    '- 판 밖 발사(`--now`)는 쓰지 마라 — 판 밖 발견은 위 「이 판을 끝내는 법」의 issue-log 로 조정 이슈에 남긴다.\n')
# 본 갈래 꼬리의 「사람 글 번호」 절(이슈 #20259 판 A) — 「누가 바랐나」 첫 규칙이 대화 번호(`--src-mid`)를 본다.
# `_decision_ask` 안에 두지 않는다: 그 절은 조수·임시 조수 꼬리에도 실려 조수 지침(`prompts/secretary.md`)과 두 벌이 된다.
# 조사·설계·plan 꼬리와 조각 꼬리(이슈 #841·#883 — 발견은 조정 이슈 로그로)는 이슈를 만들지 말라는 꼬리라 싣지 않는다.
_SRC_MID_BLOCK = (
    '\n## 사람 글 번호\n'
    '- 사람 글 때문에 `issue-new`·`issue-followup` 을 부르면 그 글 머리 「[관제소 이슈 #… 대화 c…… · 사용자가 보냄 · …]」의 '
    '대화 번호를 `--src-mid <대화 번호>` 로 붙인다 — 안 붙이면 그 이슈는 사람이 바란 일이 아니라 세션이 연 이슈로 갈린다.\n'
    '- 사람 글과 글로 적은 결정 답은 받은 턴에 `issue-said` 로 처리를 남긴다. 다른 이슈로 넘김, 일부만, 미룸, 안 함이면 까닭을 적는다.\n'
    '- 사람이 물은 것의 답은 그 턴의 끝 글 첫 문단에 적는다. 백그라운드 작업을 걸고 턴을 끝낼 때도 답을 먼저 적는다.\n')


def _frag_no_continue(iid, cid, bin_=None):
    """조각의 `issue-followup` 거절 문구(이슈 #883) — 서버 409(`handle_handoff_api`)와 조각 발사문 꼬리
    (`followup_block` 의 조각 갈래)가 **같은 말**을 해야 해서 한 곳에서 짓는다. 두 자리에 손으로 적으면 한쪽만
    고친 날 세션이 꼬리에서 읽은 말과 거절에서 읽은 말이 갈린다. `iid` 는 조각, `cid` 는 그 조정 이슈다.

    `bin/issue-followup` 이 `등록하지 못했다 409: {본문[:2000]}` 로 잘라, 넘으면 끝의 `issue-wait-decision` 안내가
    먼저 사라진다(번호가 6자리이고 `CLI_BIN` 이 120자여도 안에 드는지 테스트가 잰다). 명령은 이 파일의 다른 세션
    안내처럼 `config.CLI_BIN` 전체 경로로 적는다 — 세션의 PATH 에 bin 이 없다. 그 접두어가 세 번 들어가므로
    사이트 설정 없는 설치(절대경로)에서는 300자를 넘는다 — 자르는 길이를 2000 으로 둔 까닭이다(이슈 #1052).
    서버 409 는 출력이라 기본값은 `cli_bin_for(요청 주체)`(`config.CLI_BIN`)를 쓰고, 발사문 꼬리는 `bin_="{wd_bin}"` 을 넘겨 실행기가 채우게 한다(이슈 #1153·#1159)."""
    bin_ = cli_bin_for(auth.current()) if bin_ is None else bin_
    return ('조정 하위 이슈는 이어가지 않는다 — 하위 이슈는 닫아라. 남은 일은 '
            f'`{bin_}/issue-log {cid} "[조각 #{iid} 발견] <요지>"` 로 남기면 이슈 조정자가 새 하위 이슈로 띄운다'
            f'(먼저 남기고 `{bin_}/issue-close {iid} "<요약>" --end 절단` — 합격선을 다 닫았으면 `완료`). '
            f'결정을 기다릴 거면 `{bin_}/issue-wait-decision {iid}` 를 달고 멈춰라.')


# 컨텍스트 측정 줄 — 도구 글자는 자리표시자 `{wd_ctx}` 로 쓰고 실행기가 실행 직전 `prompt_pieces.fill_machine` 으로
# 채운다(5단계 판 B, 이슈 #1153).
_CTX_MEASURE = '측정은 `{wd_ctx}`(감 추정 금지).'


def _decision_ask(bin_, iid):
    """「## 사람에게 물을 때」 절 — 발사문 꼬리 여섯 갈래(조사·설계·구현)가 같은 글을 싣는다(이슈 #1326·#1498·#1674).

    꼴의 정본은 `watchdog:session-report` ⑤ 이고, 관제소가 받을 때 다섯 칸을 검사해(`decisions.lint_decision`) 고칠 말을
    돌려준다 — 그래서 여기는 명령 한 줄과 그 정본을 가리키는 줄만 싣는다(이슈 #1674 — 종전 1.5KB 설명이 두 자리와 겹쳤다).
    서버 검사가 못 잡는 둘은 남긴다. 눈 승인 예외를 지우지 마라 — 숫자 기본값은 기한 뒤 자동 적용되어
    (`decisions.confirm_default`) 아무도 안 본 화면이 승인으로 흐른다. 경계 결정 줄(이슈 #1474)의 낱말 목록은
    `decisions.BOUNDARY_WORDS` 와 같아야 한다 — 서버가 제목으로만 가르고, 기본값으로 진행하는 세션을 막지는 못한다.
    `--title` 전체 칸 명령과 `issue-log` 한 줄 꼴은 ⑤ 로 미뤘다(이슈 #20344 — 매 요청 고정 머리를 줄인다, 칸이 어긋나면
    서버가 고칠 칸을 찍어 거절하니 잃는 것이 적다). 첫 줄(이슈 #20153)은 대화 글로만 묻는 것을 막는 말이고, 어긴 턴은
    플러그인의 멈춤 훅(`hooks/ask-card.py`)이 되돌린다. `[기본값 적용]` 박제는 207건/60일 쓰이는 지시라 남긴다."""
    return ('\n## 사람에게 물을 때\n'
            '- 답을 바라는 것(고를 것·승인·되묻기·사람 손이 필요한 일)은 늘 결정 카드로 올려라. 대화 글에만 적은 물음은 사람이 못 본다 —'
            ' 대화에는 카드를 가리키는 한 줄만 남긴다. 답만 들으면 되는 물음은 '
            f'`{bin_}/issue-ask {iid} --short "<물음>" [--bg "<배경 한 줄>"] [--opt "<보기>" --opt "<보기>"]` 한 줄이다.'
            ' 이슈를 닫을 참이면 닫기 전에 올린다.\n'
            '- 결과를 달아 고르게 할 결정은 하나씩 '
            f'`{bin_}/issue-ask {iid} --title …`(첫 결정엔 `--goal`) — 칸은 `{bin_}/issue-ask --help`·`watchdog:session-report` ⑤,'
            ' 어긋나면 관제소가 고칠 칸을 찍어 거절한다.\n'
            '- 되돌릴 수 있는 고를 것은 `--kind <종류>` 를 단다(판 밖 등록은 `--register` 그대로). 「정했다」 답이면 권한 쪽으로 이어 가라.'
            ' 합격선·승인·원칙·규칙·예외·되돌리기 어렵거나 바깥에 닿는 실행에는 달지 않는다.\n'
            '- 화면 눈 승인·되돌리기 어려운 외부 영향 실행 승인은 `--wait` 로 올려라 — 숫자 기본값은 기한 뒤 자동 적용된다.\n'
            '- 합격선·원칙·규칙 예외를 정하는 경계 결정은 제목에 그 낱말(합격선·원칙·규칙·예외)을 넣고, '
            '답이 없으면 기본값으로 진행하지 말고 사람 답을 기다려라(`--session-default` 는 거절된다).\n'
            '- 답이 없어 기본값으로 진행했으면 그 자리에서 '
            f'`{bin_}/issue-log {iid} "[기본값 적용] <결정 요지> → <택한 값>"` 으로 박제하라.\n')


def _ctx_line(end):
    """발사문 꼬리의 컨텍스트 측정 한 줄 — `end` 는 뒤에 붙일 글자(줄바꿈이나 빈칸)."""
    return prompt_pieces.fill(_CTX_MEASURE) + end


def _budget_block(ctx_max):
    """「## 예산」 절 — 꼬리 여섯 갈래의 맨 끝(이슈 #1674). 측정 명령을 박는 이유는 `followup_block` 머리말."""
    return ('\n## 예산\n'
            f'- 컨텍스트 사용량이 {ctx_max}% 를 넘기 전에 새 작업을 벌이지 말고 마무리하라. ' + _ctx_line('\n'))


def _stop_block(iid, lead, again="세션을"):
    """「## 멈출 때」 절 — 결정 대기로 멈추는 법(이슈 #1674 — 종전엔 갈래마다 세 벌이었다). `lead` 는 갈래마다 다른
    첫 줄(닫지 말라·후속을 등록하지 말라·잔여만 남기라), `again` 은 답 뒤에 뜨는 것에 조사를 붙인 글(「세션을」·「다음 회차를」)이다.

    표식은 멈출 때만 단다 — 폴링하는 세션은 재발사 가드에 안 보일 수 있어 사람 답 한 번에 둘째 세션이 뜬다. 마지막 줄의
    `blocked:` 는 claude agents 가 결정 대기로 세우는 표식이라 `result:` 로 끝내면 done 으로 읽힌다. 주소는 관제소가 아는
    값이라 채워서 싣는다. 「열린 결정이 없다」·「답이 왔다」 거절 뒤 할 일과 issue-log 거절 뒤 할 일은 두 CLI 의 거절문이
    말한다(`decisions.handle_wait_decision`·`decisions.lint_refusal`)."""
    bin_ = "{wd_bin}"
    return ('\n## 멈출 때 (사용자 결정 대기)\n'
            f'- {lead}\n'
            f'- 결정을 올린 뒤 멈추기 직전에 `{bin_}/issue-wait-decision {iid}` 로 표식을 달아라 — 사람이 마지막 결정에 답하면 '
            f'관제소가 이 이슈에 {again} 다시 띄운다. 답을 기다리며 폴링하는 동안에는 달지 마라.\n'
            f'- 응답의 마지막 줄은 단독으로 `blocked: 관제소 결정 답 대기 — {OPS_SVC_BASE}/issues/{iid}` 로 끝내라'
            ' — `result:` 줄로 끝내지 마라.\n')


def _wait_line(iid):
    """판 장부 없는 이슈의 날짜 기다림 한 줄(이슈 #20018) — 장부가 있으면 장부 절(`pan_ledger.prompt_block`)이 `--pan` 까지 말한다."""
    return (f'- 세션이 기다릴 수 없는 조건(며칠 지켜보기 등)이 남았으면 `{{wd_bin}}/issue-followup {iid} "<제목>" --wait-until <날짜[THH:MM]> '
            f'--cond "<조건>"` 으로 넘기고 멈춰라 — 그때 관제소가 같은 이슈를 다시 띄운다. 계정 여유가 돌아올 때까지면 `--wait-room` 이다. '
            f'{condwake.GUIDE}. 닫지 않는다.\n')


def _merge_block(iid, waits="followup"):
    """「## 머지와 대기」 절 — 머지 큐 등록과 후속 대기 깃발(이슈 #1674). `waits` 가 갈래마다 다르다 —
    'followup'(기본 갈래: 후속에 깃발을 단다), 'outside'(합격선 갈래: `--wait-merge` 는 새 번호를 따고 `--wait-push` 는 같은 이슈에 잇는다 —
    `handle_handoff_api` 의 `do_merge` 판정), 'none'(다음 판 갈래:
    후속을 안 만든다).

    머지는 큐 워커가 FIFO 로 `--no-ff` 친다 — 손 머지는 금지라 등록이 유일한 길이다(EdgeSquare `.claude/merge-queue.md`).
    첫 줄(작업 브랜치에서 일하라)은 이슈 #20089 — 세션 자리가 사람의 메인 체크아웃이라, 저장소 규칙이 따로 없는 자리에선
    세션이 기준 브랜치에 바로 커밋할 수 있었다. 조사·설계 갈래는 커밋하지 않아 이 절이 안 실린다.
    `--wait-merge` 를 merge-request 등록 **뒤에** 다는 까닭: 앞서 달면 관제소가 「이미 머지됨」을 이 이슈의 옛 요청으로
    판정할 수 있다(`_merge_already_landed`). push 시각은 글에 박지 않는다 — 박아 둔 「09:00」 이 스케줄이 바뀐 뒤에도 남아
    틀린 사실이 됐다(이 판이 고친 오류, `merge_queue` 의 #760 G3-5 와 같은 이유). 시각은 설정 화면 머지 큐 카드(값은 배치 스케줄 표)가 SOT 다.
    브랜치 이름(develop)과 push 잡 이름(edge-push)도 박지 않는다 — 저장소마다 기준 브랜치와 push 길이 다르다(이슈 #20089).
    합격선 갈래에서 `--wait-merge` 가 이어붙이기가 아닌 까닭: 머지 재개는 이어진 이슈(자식·선행으로 건 후행)만 깨우는데
    이어붙이기는 새 이슈를 안 만든다 — 깃발을 달면 이어붙는 대신 새 번호가 생긴다."""
    bin_ = "{wd_bin}"
    out = ('\n## 머지와 대기\n'
           '- 기준 브랜치에 바로 커밋하지 마라 — 작업 브랜치(가능하면 워크트리)를 만들어 일하고, 착지는 아래 머지 큐 등록으로만 한다.\n'
           f'- 검증까지 초록인 브랜치는 `{bin_}/merge-request {iid} <브랜치> --green "<검증 증적>"` 으로 머지 큐에 등록하라 '
           '— 큐가 `--no-ff` 로 머지한다(손 머지 금지).\n')
    if waits == "followup":
        out += ('- 후속이 이 브랜치의 기준 브랜치 머지만 기다리면 issue-followup 에 `--wait-merge` 를 달아라'
                ' — **merge-request 를 먼저 등록한 뒤에** 단다. 머지가 끝나면 관제소가 후속을 띄운다.\n'
                '- 기준 브랜치가 원격에 push 된 뒤에야(배치 push 면 시각은 관제소 설정 화면의 머지 큐 카드) 확인할 수 있는 잔여(CI 결과 등)만 `--wait-push` 다'
                ' — 코드 후속을 여기 걸면 다음 배치까지 논다.\n')
    elif waits == "outside":
        out += ('- 합격선 안 잔여에 `--wait-merge` 를 달지 마라 — 달면 이어붙지 않고 새 번호가 생긴다. 머지 뒤로 미룰 거면'
                ' 깃발 없이 이어붙이고 다음 회차가 머지를 확인하게 하라. `--outside` 후속이 머지를 기다리면'
                ' **merge-request 를 먼저 등록한 뒤에** `--wait-merge` 를 단다.\n'
                '- 기준 브랜치가 원격에 push 된 뒤에야(배치 push 면 시각은 관제소 설정 화면의 머지 큐 카드) 확인할 수 있는 잔여(CI 결과 등)만 `--wait-push` 다'
                ' — 합격선 안이면 같은 이슈에 이어붙고 push 뒤에 다음 회차가 뜬다.\n')
    return out


# 임시 조수 꼬리 갈래(이슈 #20111 판 3) — `tempsec.MODE` 와 같은 글자다(tempsec 이 이 모듈을 싣는다 — 순환이라 글자로 둔다).
TEMP_SECRETARY_MODE = "secretary-temp"


def followup_block(iid, ctx_max, auto_next, next_pan=None, perm_mode="",
                   scope="", mode="do", spawned=False, fragment_of=None,
                   next_wait="", scope_above=True, ledger=""):
    """발사 프롬프트 꼬리 — 판을 끝내는 법·멈출 때·머지와 대기·사람에게 물을 때·판 밖 발견·예산(이슈 #30 추가요건,
    #1674 에서 제목·목록 꼴로 다시 썼다). 절마다 지시와 명령만 싣고, 이유는 이 함수와 조각 함수의 독스트링에 둔다.

    perm_mode="plan"(이슈 #197)이면 인계 절을 **설계 전용 지침**으로 바꾼다 —
    기본 꼬리는 "구현→후속 등록→issue-close" 를 전제해서, plan 모드로 띄운
    세션이 그 지시를 그대로 받으면 모드(구현 불가)와 지침(닫아라) 사이에서
    헷갈린다. plan 세션은 계획서를 내고 승인 대기에서 멈추는 것이 완료다.

    측정 명령을 프롬프트에 박는 이유: 잔량을 감으로 추정하면 조기 종료가
    난다(ctx 도구 문서의 실측 — 30% 소진을 소진 임박으로 오판). 명령 글자는 자리표시자
    `{wd_ctx}`(`config.CTX_CMD`, site `[paths] ctx_cmd`)로 채운다(`_ctx_line`).
    넘기면 다음 세션이 뜬다는 것도 세션이 알아야 한다 — 등록만으로 뜨므로 세션이
    발사까지 챙기지 않는다. `auto_next` 인자는 받기만 하고 문구를 가르지 않는다(이슈
    #1481) — 넘기는 세 길이 발사분의 그 값을 더는 안 보므로, 「발사는 사람 몫이다」
    갈래를 남기면 세션이 사람에게 띄워 달라고 넘기는 길만 남는다.

    next_pan(이슈 #115 D1)은 분할 사슬에서 **이미 등록된 다음 판**의 id —
    있으면 후속 등록 지시를 "다음 판에 얹어라"로 분기한다. 분기 없이는 세션이
    기존 지시대로 분할안과 경쟁하는 병렬 가지를 만든다(독립 리뷰 실측).
    next_wait(이슈 #1016 D4)는 그 다음 판의 대기 축(`_wait_kind` — 'merge'|'push'|'')
    이다. 대기 축이 있으면 닫기는 다음 판을 띄우지 않고 머지·push 재개가 띄운다 —
    "닫기가 이어발사를 잇는다"를 믿은 세션이 merge-request 를 빠뜨리면 사슬이 조용히
    멈추므로, 그 문장을 대기 축에 맞는 지시로 바꾼다.

    scope(이슈 #487)는 이슈 본문의 합격선 구획 전문 — 있으면 인계 지시를
    "이어달리기가 기본" 으로 바꾼다. next_pan 이 있으면 그쪽이 더 구체적이라 우선한다. 합격선 글은 발사문 위 이슈
    본문에 이미 실려 있어 꼬리는 그 구획을 가리키기만 한다(이슈 #1674 — 종전엔 본문·꼬리에 두 번 실렸다).
    `scope_above=False` 는 꼬리 앞 발사문에 그 구획이 없다는 뜻이다(사람이 고친 발사문·합격선보다 먼저 예약한 발사문)
    — 그때만 전문을 꼬리에 싣는다.

    mode(이슈 #660)는 발사 방향이다. "design" 은 plan 갈래를 **그대로**
    탄다 — 같은 뜻의 꼬리를 두 벌 두면 한쪽만 고치는 날이 온다. "probe"
    는 따로 가른다: plan 꼬리가 "계획서 파일을 쓴 뒤 ExitPlanMode" 로
    설계 산출물을 전제하는데, 조사 판의 산출물은 계획서가 아니라 현황과
    선택지다.

    spawned(이슈 #768)는 이 이슈가 판 밖 발사로 들어왔는지(`판밖발사` 태그,
    `_is_spawned`)다. do 꼬리에 판 밖 발사 규칙(`_SPAWN_RULE`)을
    싣고, 판 밖 발사로 뜬 세션에는 그 대신 금지 줄(`_SPAWN_FORBID`)을 싣는다.

    fragment_of(이슈 #841)는 이 이슈가 조각일 때 그 조정 이슈 번호다 — 조각 갈래가
    다음 판·합격선 갈래보다 앞이고, 판 밖 발견과 머지 뒤 남은 일은 조정 이슈 로그의
    `[조각 #N 발견]` 줄로 간다(판 밖 발사 규칙 자리에는 `_FRAG_SPAWN` 이 실린다). 조각은
    `issue-followup` 을 어느 갈래로도 못 쓴다 — 관제소가 409 로 거절하므로(`handle_handoff_api`,
    이슈 #883) 조각 갈래는 후속 대기 깃발을 싣지 않고 그 사실과 대신 갈 길을 적는다. 거절 문구는 서버 거절과 같은 말이라
    한 곳(`_frag_no_continue`)에서 짓는다. 조사·설계 꼬리는 이 갈래보다 앞에서 돌려주므로 조각이어도 종전 꼬리다.

    ledger(이슈 #1779)는 판 장부 절(`_ledger_block` — `pan_ledger.prompt_block`)이다. 비지 않으면 이 판을 끝내는 법
    갈래(조각·다음 판·합격선·기본) **앞**에 그대로 싣는다 — 세션은 지금 할 판을 읽은 뒤 끝내는 법을 읽는다. 조사·설계
    꼬리에는 싣지 않는다(그 판은 머지·`--pan` 을 하지 않는다). 빈 값이면 꼬리는 글자 그대로 종전이다.

    mode 가 "approve"·"review"(`launchmode.GATED`, 이슈 #20611)면 "do" 꼬리의 모든 갈래 맨 앞(판 장부 절보다 앞)에 「멈추는
    자리」 절 하나가 더 선다(`_gate_block`). 끝내는 법은 그대로 싣는다 — 산 세션이 승인을 받으면 새 회차 없이 이 발사문만으로
    만들고 닫는다. 권한 모드 plan 은 설계 꼬리라 이 절이 없다.

    mode="secretary"(이슈 #20111)는 조수 꼬리다 — 사람이 고르는 방향이 아니라 조수 이슈면 발사 자리가 정한다
    (`_tail_mode`). 끝나지 않는 이슈라 닫기·후속·머지 지시가 다 안 맞아 권한 모드·다음 판·합격선 갈래보다 앞에서 통째로
    돌려준다. 「## 예산」 절도 없다 — 조수는 백분율이 아니라 지침의 절단선에서 원장으로 세대를 넘긴다.
    mode=`TEMP_SECRETARY_MODE`(임시 조수, 판 3)도 같은 자리에서 통째로 돌려준다 — 부탁 하나를 끝내면 리포트 없이 닫는 꼬리다."""
    if mode == CHAT_MODE:
        # 일반 대화(이슈 #20544) — 이슈가 아니라 닫기·후속·합격선·예산 절이 다 안 맞아 조수 꼬리처럼 통째로 돌려준다.
        import plainchat    # 함수 안 — plainchat 이 띄울 때 이 모듈을 부른다
        return plainchat.tail(iid)
    bin_ = "{wd_bin}"  # 발사문 — 실행기가 채운다(이슈 #1153)
    if mode == TEMP_SECRETARY_MODE:
        # 임시 조수(이슈 #20111 판 3) — 부탁 하나를 끝내면 닫는다. 리포트·머지·후속 지시가 다 안 맞아 조수 꼬리처럼 통째로
        # 돌려준다. 닫기 글의 첫 줄이 조수 이슈의 결과 줄과 알림이 된다(`handle_close_api`).
        return (
            f'\n\n## 끝내는 법 ({secretary_ledger.TEMP_NAME})\n'
            f'- 부탁을 마치면 `{bin_}/issue-close {iid} "<결론 한 줄 — 띄운 이슈는 #번호>" --end 완료 --no-report "{secretary_ledger.TEMP_NAME}"` '
            f'로 닫는다. 결론이 {secretary_ledger.NAME} 대화와 알림의 첫 줄이 된다.\n'
            '- 닫기가 「안 읽은 사람 말이 있다」로 거절되면 그 말을 읽고 이어서 한 뒤 다시 닫는다.\n'
            '- issue-followup 을 부르지 마라. 코드를 고치지 말고 고칠 일은 판 밖 이슈로 띄운다 — '
            f'`{bin_}/issue-new "<제목>" --size S --body-file <본문.md> --now`.\n'
            f'- {secretary_ledger.NAME} 원장(secretary-ledger)은 쓰지 않는다.\n'
            + _decision_ask(bin_, iid) +
            f'- 답을 기다릴 때는 `--wait` 로 올리고 `{bin_}/issue-wait-decision {iid}` 를 부른 뒤 턴을 끝낸다.\n')
    if mode == "secretary":
        return (
            '\n\n## 세대를 이어 가는 법 (조수)\n'
            '- 이 이슈를 닫지 마라 — 늘 열려 있고 세대만 바뀐다. issue-close 와 issue-followup 을 부르지 마라.\n'
            '- 코드를 고치지 말고 merge-request 를 부르지 마라. 배포도 하지 마라. 고칠 일은 판 밖 이슈로 띄운다 — S 는 '
            f'`{bin_}/issue-new "<제목>" --size S --body-file <본문.md> --now`, M·L 은 '
            f'`{bin_}/issue-new "<제목>" --size <M|L> --body-file <본문.md>` 뒤에 `{bin_}/issue-launch <번호>`.\n'
            f'- 세대는 원장을 갱신한 뒤 `handoff-relay --ledger {iid}` 로만 넘긴다.\n'
            + _decision_ask(bin_, iid) +
            f'- 조수는 늘 `--wait` 로 올리고, 이어서 `{bin_}/issue-wait-decision {iid}` 를 부른 뒤 턴을 끝낸다 — '
            '이 표식이 없으면 세션이 꺼진 뒤에 온 답은 아무도 받지 못한다.\n')
    scope = prompt_pieces.protect(scope)    # 합격선은 사람 글이다 — 그 속 `{wd_…}` 는 채우지 않는다
    if mode == "probe":
        # 조사 전용 꼬리. 후속 등록·merge-request 를 안 싣는 이유는 plan 갈래와 같다 — 조사 세션이 후속을 열면 사람이
        # 방향을 정하기 전에 판이 갈라진다. 리포트 지시는 여기 두지 않는다: 본문 지침(session_prompt 의 instr)이 이미
        # 싣고, 두 자리에 쓰면 문구가 갈린다.
        return (
            '\n\n## 이 판을 끝내는 법 (조사 전용)\n'
            '- **이 이슈는 파악까지만 한다.** 코드를 고치지 말고 설계안도 내지 마라. '
            '알아낸 것·아직 모르는 것·사람이 정해야 할 선택지를 갈라 보고하는 것이 이 판의 완료다.\n'
            f'- 요지는 그 자리에서 `{bin_}/issue-log {iid} "[조사] <알아낸 것> / <사람이 정할 것>"` 로도 남겨라'
            ' — 사람은 관제소 목록에서 이 로그를 먼저 본다.\n'
            '- issue-close·후속 이슈 등록·merge-request 는 하지 마라 — 다음에 뭘 할지는 사람이 이 조사를 읽고 정한다.\n'
            + _decision_ask(bin_, iid) + _budget_block(ctx_max))
    if perm_mode == "plan" or mode == "design":
        # 설계 전용 꼬리는 **여기서 통째로 반환한다** — 아래 구현 갈래의 후속·merge-request 지시는 "후속 등록하지
        # 마라" 와 정면충돌한다(독립 리뷰). issue-log 는 ExitPlanMode **앞**이다: plan 모드에서 쓰기 Bash 는 승인 전에
        # 막힐 수 있고, 사람이 관제소에서 읽을 것은 요지가 아니라 계획서 위치·본문이다.
        #
        # plan 모드인지로 **멈추는 방법**만 가른다(이슈 #660). ExitPlanMode 는 plan 모드에만 있는 문이라, 권한 모드는
        # 그대로 두고 방향만 「설계까지」로 띄운 세션에게 그걸 부르라고 하면 없는 도구를 찾는다.
        log = f'`{bin_}/issue-log {iid} "[설계] <계획서 경로> — <핵심 결정 요지>"`'
        if perm_mode == "plan":
            head = '## 이 판을 끝내는 법 (plan 모드 — 설계까지)\n'
            steps = (f'- 계획서 파일을 쓴 뒤, ExitPlanMode 를 부르기 **전에** 그 경로와 핵심 결정을 {log} 로 남겨라'
                     ' — 사람은 관제소에서 이 로그로 계획을 찾는다.\n'
                     '- 그 다음 ExitPlanMode 로 승인을 요청하고 그 자리에서 멈춰라 — 승인 대기가 곧 이 판의 완료이고, '
                     '구현 세션은 사람이 따로 띄운다.\n')
        else:
            head = '## 이 판을 끝내는 법 (방향 「설계까지」)\n'
            steps = (f'- 계획서 파일을 쓴 뒤 그 경로와 핵심 결정을 {log} 로 남기고 거기서 멈춰라'
                     ' — 사람은 관제소에서 이 로그로 계획을 찾는다. 설계를 낸 자리가 곧 이 판의 완료이고, '
                     '구현 세션은 사람이 따로 띄운다.\n')
        return (
            '\n\n' + head +
            '- **이 이슈는 설계까지만 한다.** 코드를 고치지 말고 조사·설계·계획서 작성까지만 하라.\n'
            + steps +
            '- issue-close·후속 이슈 등록·merge-request 는 하지 마라 — 구현 이슈를 열지는 사람이 정한다.\n'
            + _decision_ask(bin_, iid) + _budget_block(ctx_max))
    shown = scope_above or not scope.strip()
    scope_ref = '위 이슈 본문의 「## 합격선」 구획' if shown else '이 절 끝의 합격선 전문'
    scope_dump = '' if shown else f'- 합격선 전문(이 발사문 위에 구획이 실리지 않아 여기 싣는다):\n{scope.strip()}\n'
    if fragment_of:
        # 조각(이슈 #841)은 다음 판·합격선 갈래보다 앞이다 — 조정자가 원장으로 조각을 굴리므로 판 밖 발견은 후속
        # 이슈가 아니라 조정 이슈 로그로 간다. 머지 뒤 남은 일도 같은 이슈에 이어붙이지 않고 같은 줄로 넘긴다(이슈
        # #883) — 조각의 issue-followup 은 서버가 갈래를 가리지 않고 거절한다. 그 거절 문구를 여기 그대로 싣는다
        # (`_frag_no_continue` 한 곳). 발견 줄·닫기·결정 표식 명령은 그 문구가 이미 적었으니 되풀이하지 않는다.
        handover = (
            f'## 이 판을 끝내는 법 (조정 이슈 #{fragment_of} 의 하위 이슈)\n'
            '- 이슈 조정자가 원장으로 하위 이슈를 굴린다'
            + (f' — 이 하위 이슈 합격선(이슈 조정자가 박음)은 {scope_ref}' if scope.strip() else '') + '.\n'
            '- 판 밖 발견(이 하위 이슈 합격선 밖의 결함·정리거리)과 머지 뒤 남은 일은 후속 이슈로 만들지 마라. '
            + _frag_no_continue(iid, fragment_of, bin_=bin_) + '\n'
            '- 머지할 브랜치가 있으면 merge-request 를 먼저 등록한 뒤 issue-close 로 닫아라(`--end <완료|절단|인계>` 필수). '
            '이슈 조정자에게 따로 보고하지 마라 — 닫힘·머지·결정 필요는 관제소가 전한다.\n'
            '- `issue-followup`(`--wait-merge`·`--wait-push` 포함)은 조정 하위 이슈에 안 맞는다 — 관제소가 어느 갈래든 위 문구로 409 거절한다.\n'
            + scope_dump)
        stop, waits = '', 'none'
    elif next_pan:
        if next_wait == "merge":
            close_line = (f'머지할 브랜치를 merge-request 로 **먼저** 등록하고 issue-close 로 닫아라 — 다음 판 #{next_pan} 은 '
                          '이 판 머지가 끝나면 자동으로 뜬다. 등록을 빠뜨리면 사슬이 여기서 멈춘다.')
        elif next_wait == "push":
            close_line = f'그 뒤 issue-close 로 이 판을 닫아라 — 다음 판 #{next_pan} 은 다음 push 배치 뒤에 자동으로 뜬다.'
        else:
            close_line = '그 뒤 issue-close 로 이 판을 닫아라 — 닫기가 다음 판 안내·이어발사를 잇는다.'
        handover = (
            f'## 이 판을 끝내는 법 (분할 사슬 — 다음 판 #{next_pan} 이 이미 등록돼 있다)\n'
            f'- 남은 작업이 있어도 새 후속 이슈를 등록하지 마라 — 잔여는 #{next_pan} 본문에 얹거나 결정 로그로 남겨라: '
            f'`{bin_}/issue-log {next_pan} "[잔여] <요지>"`\n'
            f'- {close_line} `--end <완료|절단|인계>` 는 여기도 필수다.\n')
        stop, waits = _stop_block(iid, '사용자 결정을 기다려야 해서 이어가면 안 되면 닫지 마라.'), 'none'
    elif scope.strip():
        handover = (
            f'## 이 판을 끝내는 법 (합격선은 {scope_ref})\n'
            '- 합격선 안을 다 닫았으면 위 지침대로 issue-report 뒤 issue-close 로 닫는다.\n'
            '- 남은 작업이 **합격선 안**이면 새 이슈를 만들지 마라 — 같은 이슈에 다음 회차를 이어붙인다'
            f'(응답 첫 줄이 `continue #N`, 이 이슈 #{iid} 에 다음 회차 세션이 자동으로 뜬다 — 새 번호는 안 생긴다): '
            f'`{bin_}/issue-followup {iid} "<잔여 제목>" --size <S|M|L> --body-file <잔여작업.md>`\n'
            '- 이어붙였으면 **issue-close 를 부르지 마라** — 이 이슈는 합격선을 다 채웠을 때 닫는다.\n'
            '- 잔여가 합격선 **밖**일 때만 같은 명령에 `--outside "<왜 밖인지>"` 를 붙여 후속 이슈를 따고, '
            '그 뒤 issue-close 로 이 판을 닫아라(`--end <완료|절단|인계>` 필수).\n'
            + scope_dump)
        stop = _stop_block(iid, '사용자 결정을 기다려야 해서 이어가면 안 되면 issue-followup 에 `--no-launch` 를 붙여 잔여만 남겨라.',
                           again='다음 회차를')
        waits = 'outside'
    else:
        handover = (
            '## 이 판을 끝내는 법\n'
            '- 다 끝냈으면 위 지침대로 issue-report 뒤 issue-close 로 닫는다.\n'
            '- 남은 작업이 있으면 후속 이슈로 넘긴다 — '
            f'`{bin_}/issue-followup {iid} "<후속 제목>" --size <S|M|L> --body-file <잔여작업.md>`. '
            '등록하면 후속 이슈에 새 세션이 자동으로 뜬다(`--no-launch` 로 넘긴 것만 사람이 띄운다).\n'
            '- 후속 등록이 곧 인계다 — 그 뒤 issue-close 로 이 이슈를 닫아라(`--end <완료|절단|인계>` 필수).\n')
        stop = _stop_block(iid, '사용자 결정을 기다려야 해서 이어가면 안 되면 후속을 등록하지 마라(또는 `--no-launch`).')
        waits = 'followup'
    spawn = _FRAG_SPAWN if fragment_of else (_SPAWN_FORBID if spawned else _SPAWN_RULE)
    if ledger:
        handover = ledger + '\n' + handover    # 장부 절도 줄바꿈으로 끝난다 — 이웃 절처럼 빈 줄 하나로 띄운다
        spawn = _SPAWN_LEDGER_LINE + spawn
    wait = '' if ledger or waits == 'none' else _wait_line(iid)      # 조각은 거절되고, 다음 판이 있으면 잔여는 그 판 몫이다
    return ('\n\n' + _gate_block(iid, mode) + handover + stop + _merge_block(iid, waits) + wait + _decision_ask(bin_, iid)
            + '\n## 판 밖 발견\n' + spawn + ('' if fragment_of else _SRC_MID_BLOCK) + _budget_block(ctx_max))


def _gate_block(iid, mode):
    """방향이 승인을 받는 것(`launchmode.GATED`)이면 「멈추는 자리」 절과 빈 줄 — 아니면 "". 승인 기록을 못 읽으면 승인 전 글이다:
    발사는 되어야 하고, 머지 막이는 따로 기록을 읽는다."""
    if mode not in launchmode.GATED:
        return ""
    conn = None
    try:
        conn = tracker.connect()
        return launchmode.stop_section(conn, iid, mode) + "\n"
    except (sqlite3.Error, OSError):
        return launchmode.stop_section(None, iid, mode) + "\n"
    finally:
        if conn is not None:
            conn.close()


CHAT_MODE = "chat"          # 일반 대화의 꼬리 갈래(이슈 #20544) — 사람이 고르는 방향(`SESSION_MODES`)에는 없다


def _tail_mode(row, mode="do"):
    """`followup_block` 에 넘길 방향 — 조수 이슈(이슈 #20111)면 무엇을 골라 띄웠든 조수 꼬리, 임시 조수 이슈면 임시 조수
    꼬리(`TEMP_SECRETARY_MODE`), 일반 대화(이슈 #20544)면 대화 꼬리(`CHAT_MODE`)다. 이슈로 바꾼 대화는 보통 이슈다."""
    if tracker.is_chat(row):
        return CHAT_MODE
    if secretary_ledger.is_secretary(row):
        return "secretary"
    return TEMP_SECRETARY_MODE if secretary_ledger.is_temp(row) else mode


def _side_run_line(conn, iid, mode, model, pc):
    """발사문 끝의 「API 모델 일꾼」 절(`siderun.guide`, 이슈 #20731) — 코드를 고치는 방향이고 관제소 PC 에서 뜰 때만이다. `model` 은 지금 띄울 모델이다."""
    if pc or mode not in ("do", *launchmode.GATED):
        return ""
    import siderun      # 함수 안 — 둘 다 켠 관제소에서만 할 말이 있다
    return siderun.guide(conn, iid, model)


def _cut_pct(row, ctx_max):
    """세션에 실을 끊을 선(%) — 발사의 컨텍스트 상한이고, 조수 이슈면 조수의 값(`secretary.CUT_PCT`)이다(이슈 #20692)."""
    if secretary_ledger.is_secretary(row):
        import secretary    # 함수 안 — secretary 가 이 모듈을 부른다(순환)
        return secretary.CUT_PCT
    return ctx_max


def _ledger_block(row):
    """발사문의 판 장부 절(이슈 #1779) — 장부가 없으면 "". 판 제목·상태 줄은 사람이 쓴 본문 글이라 본문을
    `protect` 로 감싼 뒤 읽는다(이슈 #1153) — 그 속 `{wd_…}` 는 채우지 않고, 절의 명령 `{wd_bin}` 만 채운다.
    받은 팀원 요청 이슈는 본문 전체가 팀원 글이라 그 속 이정표를 판 장부로 올리지 않는다(이슈 #20494 판 2, 감싸기 밖 지시 막이)."""
    import tooltoken   # 함수 안 — `session_prompt` 와 같은 까닭
    if tooltoken.is_teammate_ask(row):
        return ""
    return pan_ledger.prompt_block(prompt_pieces.protect(row["body"] or ""), row["id"])


def _in_coord_tree(conn, iid):
    """이 이슈가 조정 이슈이거나 그 아래(조각·조각의 후속·그 후속…)인가(이슈 #841) — 자신과
    조상을 위로 걸어 하나라도 조정 이슈면 참이다. 사슬 뿌리만 보면 일반 이슈 밑에 놓인 조정
    이슈와 그 조각이 빠진다."""
    return any(coord.is_coord(tracker.get(conn, i))
               for i in (iid, *tracker.ancestor_ids(conn, iid)))


_TITLE_CHAIN_MARK = re.compile(r"\A\[(\d+)/(\d+)\]")


def _current_pan(conn, iid):
    """이슈 본문 판 장부의 지금 판 `(k, n, 판 제목)` — 장부가 없거나 지금 판이 없으면 None(이슈 #1994)."""
    row = tracker.get(conn, iid)
    pans = pan_ledger.parse_ledger((row or {}).get("body") or "")
    cur = pan_ledger.current(pans) if pans else None
    return (cur.k, cur.n, cur.title) if cur else None


def _session_display(conn, iid, title):
    """발사할 세션의 표시 이름(`claude --name`, 이슈 #1208·#1225·#1994) — `#N [R-k/n ]K회 제목`,
    판 장부의 지금 판(`pan_ledger.current`)이 있으면 `#N 판k/n K회 판제목`(판이 사슬 위치·이슈 제목을 이긴다).

    판 위치는 **제목 앞의 `[k/n]` 이 있으면 그 값**이다 — 판 짜기와 사람이 쓴 번호가 이슈 목록에
    보이는 번호라, 이름이 다른 번호를 말하면 같은 판이 두 화면에서 갈린다(실측: #1159 `[8/14]` 를
    사슬로 세면 설계 판 #1151 이 끼어 9/15). 표기가 없을 때만 `parent_id` 사슬에서 센다(출발점 포함).
    회차 K 는 이 이슈의 세션 **행 수** + 1 이다(출처 가리지 않음 — commit·repair·inherit·attach·launch 모두).
    콘솔 세션 목록의 「N회차」(`_sessions_list`)와 같은 셈이라 새 세션 이름의 회차가 그 행의 회차와 같다 —
    묶인 세션만 세던 옛 규칙은 커밋으로 붙은 손 세션·수리 세션을 빼 화면 회차와 이름 회차가 갈렸다(#1989 실측:
    행 9개에 이름은 2회·3회가 거듭 나왔다). R 은 사슬 출발 이슈(`tracker.chain_root_id`) — 판 위치가 제목
    표기에서 왔어도 출발 번호는 늘 parent_id 사슬에서 잰다(#1225). 이름 조립은 `claude_run.issue_display`.

    일반 대화(이슈 #20544)는 번호·회차 없이 대화 이름이다(`plainchat.session_name`) — 발사 길 둘과 relay-facts 가 여기를 지난다."""
    if tracker.is_chat(tracker.get(conn, iid)):
        import plainchat    # 함수 안 — `followup_block` 과 같은 까닭
        return plainchat.session_name(title)
    k = len(tracker.sessions_for(conn, iid)) + 1
    pan = _current_pan(conn, iid)
    if pan:
        return claude_run.issue_display(iid, title, k, pan=pan)
    mark = _TITLE_CHAIN_MARK.match(title or "")
    if mark:
        pos = (int(mark.group(1)), int(mark.group(2)))
    else:
        ids = [r["id"] for r in tracker.chain_of(conn, iid)]
        pos = (ids.index(iid) + 1, len(ids)) if iid in ids and len(ids) >= 2 else None
    root = tracker.chain_root_id(conn, iid) if pos else None
    return claude_run.issue_display(iid, title, k, pos, chain_root=root)


def _next_open_pan(conn, iid):
    """같은 사슬에서 이 이슈 뒤에 진행할 다음 판(행) — 미완 구성원 중 id 가 이
    이슈보다 큰 최소 id. 없으면 None(이슈 #115 D1).

    id 비교로 '형제·자식'을 근사한다 — 사슬은 시간순으로 자라 조상은 항상 더
    작은 id 라, N판 동시 open 사슬에서 판 2를 보면서 열린 판 1(부모)을 '다음'
    으로 집는 역주행을 막는다.

    조정 이슈와 그 후손 전부(조각·조각의 후속·그 후속…)는 None 이고, 후보에서도 조정
    이슈 트리의 이슈는 뺀다(이슈 #841 spec 8절) — 아래 주석."""
    # 조정 이슈와 그 후손은 사슬로 굴리지 않는다(이슈 #841 spec 8절) — 조각은 형제라 서로의
    # 「다음 판」이 되어, 발사문이 「다음 판이 등록돼 있다」를 말하고 닫기가 `coord-launch` 의
    # 의존 검사(spec 11.5) 없이 형제를 이어 발사했다. 조정 이슈는 사슬의 뿌리라 첫 조각을 다음
    # 판으로 집는다. **조각의 후속(조정 이슈의 손자 이하)도 같다** — 조정 이슈도 조각도 아니라서
    # 직접 부모만 보면 빠지고, id 가 더 큰 형제 조각을 다음 판으로 집는다(`_in_coord_tree`).
    # **후보에서도 같은 판정으로 뺀다** — 조정 이슈가 일반 이슈 밑에 놓이면 같은 트리의 일반
    # 이슈가 id 가 더 큰 조각(또는 조정 이슈 자신)을 다음 판으로 집어, 닫기가 같은 검사 없이
    # 그 조각을 띄운다. 일반 이슈의 위쪽 조상은 접지 않는다 — 조정 이슈 트리의 이슈만 후보에서
    # 빠지고 일반 형제는 종전대로 집는다. `open_chain_members` 는 건드리지 않는다(안내 줄과
    # 사슬 렌더도 먹인다) — 여기서만 접는다.
    #
    # 후보는 사슬이 아니라 **트랙**이다(이슈 #1799, `_track_open_members`) — `--outside` 로 딴 판 밖 후속과 그 아래는
    # 부모의 다음 판이 아니고(부모 다음 회차가 잔여를 그리로 보냈다), 판 밖 후속도 부모 트랙을 다음 판으로 안 집는다.
    #
    # 임시 조수(이슈 #20111 판 3)는 조수 이슈의 자식이라 서로 형제다 — 판이 아니라 따로 맡은 부탁이다. 임시 조수의 다음 판은
    # 없고, 후보에서도 뺀다. 안 빼면 하나를 닫을 때 닫기가 id 가 더 큰 형제를 「다음 판」으로 띄운다.
    if _in_coord_tree(conn, iid) or secretary_ledger.is_temp(tracker.get(conn, iid)):
        return None
    rows = [r for r in _track_open_members(conn, iid)
            if r["id"] > iid and not r["is_req"] and not _in_coord_tree(conn, r["id"])
            and not secretary_ledger.is_temp(r)]
    return min(rows, key=lambda r: r["id"]) if rows else None


def _track_open_members(conn, iid):
    """iid 트랙의 열린 다른 구성원(이슈 #1799, `tracker.open_track_members`) — 다음 판(`_next_open_pan`)과 닫기의 완주
    판정(`done_chain`)이 「이 판 뒤에 남은 몫」으로 읽는 집합이다. 트랙은 가장 가까운 판 밖 후속(`tracker.OUTSIDE_TAG`)
    조상·자신, 없으면 사슬 시작점에서 걸되 판 밖 후속 자식으로는 내려가지 않는다. 사슬 진행 표시는 이걸 안 쓴다."""
    return tracker.open_track_members(conn, iid)


def _fragment_of(row):
    """조각이면 그 조정 이슈 번호, 아니면 None(이슈 #883) — 일반 이슈에만 맞는 안내(이어붙기·후속 등록)를 조각에 싣지
    않으려 발사문 본문(`session_prompt`)과 재해석 프롬프트(`reinterpret_prompt`)가 묻는다. 첨부·로그 블록
    (`_files_block`·`_logs_block`)처럼 자기 연결로 묻고, 부모가 없으면 묻지도 않는다. 조회 실패는 None — 일반 이슈의
    종전 문구가 나가고, 조각 꼬리(`followup_block`)는 발사 자리가 따로 싣는다."""
    if not (row or {}).get("parent_id"):
        return None
    try:
        conn = tracker.connect()
        try:
            return coord.parent_coord(conn, row["id"], row)
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _has_ux_tag(row):
    """태그를 쉼표로 쪼갠 원소 중 정확히 `ux` 가 있나(이슈 #1215) — 부분 일치(`uxd`·`관제소ux`)는 아니다."""
    return "ux" in (t.strip() for t in (row.get("tags") or "").split(","))


# 화면 이슈 조각(이슈 #1215, 설계 4.3) — 태그 `ux` 인 이슈의 조사만 밖의 발사에 싣는다(조사만은 화면을 안
# 낸다). 조건부 문장인 까닭: `ui-ux-expert` 는 개인 에이전트라 팀 실행기(#1153)로 남의 머신에서 뜬 세션엔
# 없을 수 있다. 태그가 없으면 프롬프트는 종전과 바이트가 같다(tests/test_issue1215.py).
UX_AGENT_INSTR = (
    '- 화면: 이 이슈는 화면 이슈다(태그 ux). 사용 가능한 agent 목록에 `ui-ux-expert` 가 있으면 착수할 때 `~/.claude/notes/ux-agent.md` 를 읽고,\n'
    '  그 노트의 「띄우지 않는 때」(승인된 설계를 구현하는 판, 고칠 대상이 정해진 결함 등)가 아니면 쓰는 장면을 확인해 그 에이전트를 띄워 판단과 시안을 받은 뒤 진행하라. 없으면 이 줄은 무시한다.\n')


def _pc_board_now():
    """`pcs.json` 의 PC 목록 — 파일이 없거나 `ts` 가 `pcs.STATE_FRESH_S` 보다 묵었으면 None(낡은 판정을 발사문에 안 싣는다)."""
    st = pcs.read_state()
    if not st or not isinstance(st.get("pcs"), list) or time.time() - (st.get("ts") or 0) > pcs.STATE_FRESH_S:
        return None
    return st["pcs"]


def _pc_kinds_for(row):
    """이 이슈의 저장소가 선언한 `pcrun.kinds`(종류 → 명세). 선언에 종류가 없으면 `{}`, 저장소를 못 골랐거나 선언을 못 읽었으면
    None(「없다」가 아니라 「모른다」다, 이슈 #20730)."""
    conn = tracker.connect()
    try:
        key = repos.repo_key_for(conn, row["id"])
    finally:
        conn.close()
    spec = config.merge_repo(key) if key else None
    return None if spec is None else (spec.get("pcrun") or {}).get("kinds") or {}


def _pc_block(row, mode):
    """발사문 지침 뒤에 붙는 「쓸 수 있는 PC」 절(이슈 #20228 판 3) — 'probe' 밖의 방향만, 어떤 실패도 빈 글(발사는 되어야 한다).
    `{wd_bin}` 자리표시자가 있어 `protect` 밖에 둔다(실행기가 채운다)."""
    if mode == "probe":
        return ""
    try:
        kinds = _pc_kinds_for(row)
        if kinds is None:
            return ""
        if not kinds:                       # 선언이 없는 저장소의 세션도 노는 PC 가 있다는 것은 안다(이슈 #20730)
            import pcgoes
            return pcgoes.prompt_hint(_pc_board_now())
        return pcs.prompt_section(_pc_board_now(), kinds, time.time())
    except Exception:  # noqa: BLE001
        return ""


def session_prompt(row, mode="do", coming=False):
    """`_session_prompt` 의 글. 다른 PC 에서 옮겨 온 뒤 첫 회차면 그 사정을 적은 절이 뒤에 붙는다(이슈 #20676, `pcmove.moved_note`)."""
    import pcmove       # 함수 안 — 다른 PC 가 있을 때만 읽을 것이 있다
    try:                # 절마다 여닫지 않고 하나를 같이 쓴다 — 상세 화면이 이 글을 그린다(`tests/test_db_opens.py`, 이슈 #20862)
        conn = tracker.connect()
    except sqlite3.Error:
        conn = None     # 못 열면 절마다 스스로 열어 보고, 안 되면 그 절만 빠진다
    try:
        text = _session_prompt(row, mode, coming, conn)
    finally:
        if conn is not None:
            conn.close()
    return text + pcmove.moved_note(row)


def _session_prompt(row, mode="do", coming=False, conn=None):
    """사람 발사 폼(이슈 상세 머리 줄 아래 「옵션 바꿔 띄우기」 접이) textarea 기본값 — spec 템플릿 그대로. 부류 라벨은
    tracker.KIND_LABEL, 없는 값(태그·마감·약속일)은 '-'.

    이슈에 프로젝트가 붙어 있으면(이슈 #26) 본문 앞에 **연결된 프로젝트
    전부**의 브리프·appId·담당·일정·열린 형제 이슈를 얹고, 마무리 지침에
    key 별 브리프 갱신을 더한다 — 세션이 "이 작업이 프로젝트 어디쯤인지"를
    발사 시점에 이미 알고 시작하게 하는 자리다. 발사 시점까지 쌓인 결정
    로그도 본문과 지침 사이에 끼운다(이슈 #10 복기) — 발사 전에 사람이
    적어 둔 처리 방향·과거 결정이 세션에 닿는 유일한 자동 경로다. 프로젝트
    없고 로그 없는 이슈는 종전 문구와 바이트 동일(전문 등가 테스트가 고정).

    mode(이슈 #660)는 발사 방향 — 세션이 **어디까지 하고 멈추나**다.
    'do'(공장값)는 종전 문구 그대로고, 'design'·'probe' 는 머리말의 동사와
    지침 절을 바꾼다. 분석 두 갈래의 공통점은 **issue-close 지시를 아예 안
    싣는 것**이다 — 문구로 말리는 대신 지시를 빼는 쪽만이 기계 강제다
    (`scope_instr` 이 이미 쓰는 논거). 목록 밖 값은 'do' 로 떨어진다:
    발사가 값 검증 때문에 막히면 안 된다(parse_ctx 와 같은 계약). 'approve'·'review'(이슈 #20611)의 본문은 'do' 와 같은 글이다 —
    어디서 멈추는지는 꼬리(`followup_block`)만 말한다. 사람이 고친 발사문에도 꼬리는 붙어 방향이 빠지지 않는다.

    조수 이슈(태그 `조수`, 이슈 #20111)는 방향과 상관없이 조수 발사문(`secretary.build_prompt`)이다 — 발사 길마다
    갈라 두면 한 길이 빠진 날 조수가 「처리하고 닫아라」를 받는다. 임시 조수 이슈(태그 `임시조수`)도 같은 자리에서
    임시 조수 발사문(`tempsec.build_prompt`)으로 갈린다. 일반 대화(이슈 #20544)도 같은 까닭으로 여기서 갈린다 — 이 길로 오는
    대화는 사건 깨우기처럼 앞 세션을 잇는 새 세션이다(새 대화의 첫 발사문은 `plainchat.start` 가 짓는다)."""
    if tracker.is_chat(row):
        import plainchat    # 함수 안 — `followup_block` 과 같은 까닭
        return plainchat.wake_prompt(row, coming)
    if secretary_ledger.is_temp(row):
        import tempsec      # 함수 안 — tempsec 이 이 모듈을 부른다(순환)
        conn = tracker.connect()
        try:
            return tempsec.build_prompt(conn, row)
        finally:
            conn.close()
    if secretary_ledger.is_secretary(row):
        import secretary    # 함수 안 — secretary 가 이 모듈을 부른다(순환)
        conn = tracker.connect()
        try:
            return secretary.build_prompt(conn, row, gen=secretary.generation(conn, row["id"]))
        finally:
            conn.close()
    bin_ = "{wd_bin}"  # 발사문 — 실행기가 채운다(이슈 #1153)
    if mode not in defaults.SESSION_MODES:
        mode = "do"
    kind = row.get("kind") or "normal"
    kind_label = tracker.KIND_LABEL.get(kind, kind)
    tags = row.get("tags") or "-"
    due = row.get("due") or "-"
    promised = row.get("promised") or "-"
    # 유지보수 표기(이슈 #189 5항)는 있을 때만 조각을 더한다 — 표기 없는
    # 이슈는 종전 문구와 바이트 동일(전문 등가 테스트 계약 유지).
    maint = " / 유지보수: 기술지원시스템 등록 대상" if row.get("maint") else ""
    support = (f'기술지원 등록 건: {row["support_url"]}\n'
               if row.get("support_url") else "")
    # 'do' 는 '처리' 라 종전 문자열과 바이트 동일하다.
    verb = {"design": "설계 검토", "probe": "조사"}.get(mode, "처리")
    # 이어달리기 회차(이슈 #1674)는 최신 `[잔여 본문]` 을 줄바꿈 그대로 본문 **앞**에 세운다 — 로그 목록 한 줄에 묻으면
    # 이번 회차의 가장 중요한 지시가 가장 안 보이고, 1회차 본문(「새 워크트리를 만든다」)과 어긋날 때 무엇이 우선인지
    # 말하는 자리가 없다(#1654 2회차 실측). 회차가 아니면 종전 머리 그대로다.
    cur = _current_handoff(row["id"], conn)
    import tooltoken   # 함수 안 — 바깥 도구가 넣은 이슈의 본문 머리(이슈 #20434 판 2). 나머지 이슈는 본문 그대로
    lead = (f'## 이번 회차 — 아래 이슈 본문보다 이 지시가 우선\n\n{cur["body"]}\n\n'
            '## 이슈 본문 (처음 발사 때 글 — 위 「이번 회차」 지시가 우선)\n\n') if cur else ''
    head = (
        f'관제소 이슈 #{row["id"]} 「{tooltoken.title_for_prompt(row)}」 {verb}.\n'
        '\n'
        f'{lead}{tooltoken.wrap_for_prompt(row, row.get("body") or "")}\n'
        '\n'
        f'부류: {kind_label} / 태그: {tags} / 마감: {due} / 약속일: {promised}'
        f'{maint}\n'
        f'{support}'
        f'이슈: {OPS_SVC_BASE}/issues/{row["id"]}\n'
    )
    # 합격선 기록 지시는 **아직 합격선이 없는 이슈에만** 싣는다(재리뷰 NEW-2).
    # `apply_scope` 는 재호출을 덮어쓰므로, 이미 사용자 승인 합격선이 박힌
    # 이슈에 이 지시를 실으면 2회차 무인 세션이 그 경계를 조용히 갈아치운다 —
    # 새 번호냐 이어붙이기냐를 가르는 유일한 근거가 그 구획이다. "이미 있으면
    # 부르지 마라" 를 문구로 덧대는 길도 있지만, 지시를 아예 안 싣는 쪽만이
    # 기계 강제다(세션의 자가 판단에 안 맡긴다). 승인분은 본문 그대로 이 프롬프트
    # 앞머리에 이미 전문이 실려 있어, 안 실어도 세션은 경계를 본다.
    # 이유 문장만 조각(이슈 #883)이 갈린다 — 조각은 어느 갈래로도 이어가지 못해(`handle_handoff_api` 409) 「이 이슈에
    # 다음 회차로 이어붙는다」가 거짓이고, 꼬리(`followup_block`)가 반대로 말한다. 일반 이슈의 문구는 바이트 그대로다.
    # 고객 판의 두 칸(이슈 #1477) — 고객 실행 조건과 피하고 싶은 방식은 코드에서 못 읽어, 비워 두면
    # 초안·시안을 다 지은 뒤에 조건으로 붙는다. 조각 문구엔 안 붙인다 — 조각 합격선은 이슈 조정자 몫이라
    # 두 칸도 조정자 지시문(prompts/coordinator.md)이 묻는다. 이미 합격선이 박힌 이슈엔 지시 자체가 없다.
    scope_instr = '' if _scope_counts(row) else (
        '- 합격선: 이번 판 합격선을 사용자에게 승인받았으면 그 자리에서 '
        f'`{bin_}/issue-scope {row["id"]} "<합격선>" --out "<~는 밖>"` '
        + ('로 기록하라 — 그 경계가 있어야 합격선 안에서 닫을 일과 판 밖 발견(조정 이슈 로그로 '
           '넘길 일)이 갈린다.\n' if _fragment_of(row) else
           '로 기록하라 — 그 경계가 있어야 합격선 안 잔여가 새 번호를 따지 않고 '
           '이 이슈에 다음 회차로 이어붙는다.\n' + SCOPE_FIELDS_INSTR))
    # 분석 두 갈래(#660)는 리포트는 남기되 닫지 않는다 — '판을 닫았으면'
    # 이라는 조건절을 빼야 리포트가 실제로 생긴다(닫지 않는 판에서 그
    # 조건은 영원히 거짓이다).
    report_instr = (
        '- 리포트: 끝내기 전에 결과 리포트(HTML)를 diff-report 로 만들어 이슈에 붙여라 — '
        f'`{bin_}/issue-report {row["id"]} <리포트.html> "<회차 제목>"`(절차는 watchdog:session-report 스킬).\n'
        '- **issue-close 를 부르지 마라** — 이 이슈는 사람이 결과를 읽고 다음 방향을 정할 때까지 열어 둔다.')
    # 화면 이슈 조각(#1215)은 조사만 밖의 방향에, 「## 지침」 머리 바로 뒤에 — 착수 때 읽히는 자리다.
    ux_instr = UX_AGENT_INSTR if mode != "probe" and _has_ux_tag(row) else ''
    # 받는 사람 점검 지시(이슈 #1975 설계 6.10)도 조사만 밖의 방향에, 합격선 기록 지시 바로 뒤에 — 조사는 그대로다.
    check_instr = _req_check_instr(row) if mode != "probe" else ''
    if mode == "design":
        instr = (
            '\n'
            '## 지침\n'
            '위 이슈를 조사해 설계안을 내고 거기서 멈춰라 — 이 판은 설계까지다.\n'
            '- 코드를 고치지 마라(조사에 필요한 읽기·실측은 해도 된다). 접근 2~3개를 트레이드오프와 함께 내고 하나를 권고하라.\n'
            f'{ux_instr}'
            f'{scope_instr}'
            f'{check_instr}'
            + report_instr)
    elif mode == "probe":
        instr = (
            '\n'
            '## 지침\n'
            '위 이슈의 현황을 파악해 보고하라 — 이 판은 조사까지다.\n'
            '- 코드를 고치지 말고 설계안도 내지 마라. 알아낸 것·아직 모르는 것·사람이 정해야 할 선택지를 갈라 적어라. '
            '넘겨짚은 것과 실측한 것도 갈라라.\n'
            f'{scope_instr}'
            + report_instr)
    else:
        instr = (
            '\n'
            '## 지침\n'
            '위 이슈를 처리하고, 마지막에 결과 요약과 남은 일을 보고하라.\n'
            '- 착수: 손대기 전에 비교 기준(전 상태)을 찍어 둬라 — 방법은 watchdog:session-report 스킬 ⓪.\n'
            f'{ux_instr}'
            f'{scope_instr}'
            f'{check_instr}'
            '- 리포트: 판을 닫았으면 결과 리포트(HTML)를 diff-report 로 만들어 이슈에 붙여라 — '
            f'`{bin_}/issue-report {row["id"]} <리포트.html> "<회차 제목>"`(절차는 watchdog:session-report 스킬).\n'
            '- 닫기: 다 끝냈으면(남은 일이 인계뿐인 상태 포함) '
            f'`{bin_}/issue-close {row["id"]} "<한 줄 요약>" --end <완료|절단|인계>` 로 이슈를 닫고 이 세션을 정리하라. '
            '--end 는 필수다 — 완료=합격선 안을 다 닫았다 · 절단=합격선 안이지만 여기서 그만두기로 했다(미완이 아니다) · '
            '인계=후속으로 넘겼다.\n'
            '- 리포트가 한 건도 없으면 닫히지 않는다 — 리포트가 어울리지 않는 작은 작업만 `--no-report "<사유>"` 로 닫는다.\n'
            '- 중간에 막혔거나 사용자 결정을 기다리는 상태면 닫지 말고 그대로 두어라.'
        )
    ctx, tail = _projects_context(row, conn)
    # 머리(제목·본문·태그)와 블록(로그·채팅·상류·의존)은 사람 글이다 — `protect` 로
    # 감싸 그 속 `{wd_…}` 가 실행기의 채우기를 지나도 글자 그대로 남게 한다(이슈 #1153). 지침과 꼬리, 프로젝트 맥락과
    # 첨부 절은 기계 자리표시를 담는다 — 뒤의 둘은 그 안의 사람 글을 스스로 감싼다.
    P = prompt_pieces.protect
    return (ctx + P(head) + _files_block(row["id"], conn) + P(_logs_block(row["id"], lifted=cur["id"] if cur else None, conn=conn)
                                 + _chat_block(row["id"])
                                 + _upstream_block(row["id"], conn) + _deps_block(row["id"], conn))
            + _said_block(row["id"], conn) + instr + _pc_block(row, mode) + tail)


# 발사 프롬프트에 싣는 결정 로그 상한 — 로그는 한 줄 필드라 보통 짧지만,
# 오래 산 이슈의 전체 이력이 프롬프트를 밀어내지 않게 최근 것만 싣는다.
PROMPT_LOG_MAX = 10

# 결정 재개(이슈 #580) 기록 행의 접두어 — 표식 켬/끔(decisions.py:284,
# 265), 대기·성공·실패(batch.py:1978~2038)가 남기는 로그가 전부 이걸로
# 시작한다. `_logs_block` 이 창을 채울 때 이 접두로 시작하는 행을
# 건너뛴다 — 이 행들은 재개 판정의 **기록**이라 이슈 페이지에는 남아야
# 하지만, 10행 창을 차지하면 인계 본문(`[잔여 본문]`)이 밀려난다(최종
# 리뷰 I-1). batch.py·decisions.py 의 로그 문구 자체는 바꾸지 않는다.
DECISION_RESUME_LOG_PREFIX = "[결정 재개"

# 이어달리기 잔여 본문 로그의 접두어. `_log_continue_body` 가 쓰고
# `_logs_block` 이 읽는다 — 두 곳에 글자로 박으면 한쪽만 고쳐도 접기가 조용히
# 멎으니 상수 하나로 묶는다.
CONTINUE_BODY_TAG = "[잔여 본문]"
# 옛 회차 잔여 본문을 프롬프트에서 접는 길이(이슈 #494 B4). 다음 회차가 정말
# 필요한 것은 **이번** 잔여 전문 하나뿐이다 — 5회차 전 인계문 전문은 이미
# 실행된 지시라 자리만 먹는다. 실측(2026-09-10 라이브 스모크): 8,000자 본문
# 하나가 다음 회차 프롬프트 13,685자를 차지해 10행 창을 통째로 삼켰다.
# 그래서 상한(CONTINUE_BODY_MAX)을 낮추는 대신 — 낮추면 **이번** 인계문이
# 잘려 나르는 정보가 줄어든다 — 창에서 옛 것만 접는다. 200자는 "무슨 잔여였는지
# 알아보되 되읽히지는 않는" 길이다(제목 + 첫 문장). 전문은 이슈 페이지에 남는다.
OLD_CONTINUE_BODY_KEEP = 200

# 닫기 거절문에 싣는 미응답 결정 목록의 행 수 상한(리뷰 C1). 거절문은 **CLI 가
# 자른 뒤** 세션에게 닿으므로(`bin/issue-close` 의 MAX_ERR_CHARS), 목록이 길수록
# 아래 탈출구 명령이 먼저 잘린다. 3 은 "왜 막혔는지 알아보는 데 필요한 최소"다 —
# 전수는 이슈 페이지가 낸다.
DECISION_HEADS_MAX = 3


def carried_mark(conn, e):
    """닫기 거절문 결정 줄의 이월 출처 표시(이슈 #2006) — 다른 이슈에서 넘어온 결정이면 ` (이월: #<이슈>.<순번>)`.

    이월된 결정은 이 이슈 주제와 무관할 수 있다(메모리 closing_issue_orphan_decision: #294 에 #292 의 DB 접근
    결정이 딸려 와 있었다). 출처가 같은 이슈거나 출처 행을 못 찾으면 빈 글이다."""
    src = e["carried_from"] if "carried_from" in e.keys() else None
    if not src:
        return ""
    got = conn.execute("SELECT issue_id, seq FROM issue_decision WHERE id=?", (src,)).fetchone()
    if got is None or got[0] == e["issue_id"]:
        return ""
    return f" (이월: #{got[0]}.{got[1]})"


def carried_note(conn, pending):
    """이월 결정이 있으면 닫기 거절문에 붙이는 한 줄 — 없으면 빈 글(이슈 #2006)."""
    n = sum(1 for e in pending if carried_mark(conn, e))
    return (f"\n  그중 다른 이슈에서 이월된 결정 {n}건 — 이 이슈 주제와 다르면 issue-new 로 새 이슈를 열어 "
            "그 결정을 [결정 필요] 로 다시 올리고, --drop-decisions 사유에 새 번호를 적어라(같이 닫으면 그 결정도 묻힌다)."
            if n else "")


def register_ask_note(pending):
    """닫기 거절문에 붙이는 판 밖 등록 물음 한 줄(이슈 #1473) — 없으면 빈 글."""
    n = len(tracker.register_asks(pending))
    return (f"\n  그중 판 밖 등록 물음 {n}건 — 답 없이 닫으면 그 발견은 다시 볼 자리가 "
            "없다(결정 대기 화면에서도 빠진다)." if n else "")


def _registered_gate(conn, iid, bin_):
    """「등록」이나 「이 판에서」로 답했는데 처리 줄이 없는 판 밖 등록 물음이 있으면 닫기 거절문, 없으면 ''
    (이슈 #1609, 「이 판에서」 갈래는 #1795).

    #1473 은 답 없는 등록 물음만 막았다. #1595·#1597 은 답이 닫기 3~11분 전에 왔는데 세션이 결정을 다시
    읽지 않고 닫아 「등록」 답 다섯 건이 이슈 없이 묻혔다 — 게이트가 「답했음」만 봤기 때문이다. 탈출구 플래그는
    두지 않는다: 하지 않기로 했으면 그 사유를 처리 줄로 남기는 것이 곧 길이다(묻히는 대신 이유가 남는다).
    목록은 `DECISION_HEADS_MAX` 로 자른다 — CLI 가 거절문을 자르면 아래 명령이 먼저 잘린다(리뷰 C1).

    「머지 뒤 바로 띄운다」 안내는 이 판의 머지 요청 상태로 갈린다. 기다리는 요청이 있으면 그 머지가 깨우니
    `--dep`+`wait:merge` 다. 이미 착지했으면 깨울 머지가 다시 오지 않으니 바로 `issue-launch` 다
    (`_merge_already_landed`, `issue-followup --wait-merge` 와 같은 판정). 기다리는 요청이 없으면(요청 없음·실패만)
    닫는 판 뒤에 머지가 올지는 세션만 안다 — 머지할 브랜치가 없는 판(조사·운영)에 `wait:merge` 만 안내하면 그
    후속은 영영 안 뜨므로 두 길을 함께 적는다(#1795 독립 확인 1회차)."""
    rows = tracker.unregistered_register_answers(conn, iid)
    if not rows:
        return ""
    tag = tracker.REGISTER_DONE_TAG
    heads = "\n".join(
        f'  - {iid}.{r["seq"]} {(r["title"] or "").replace(chr(10), " ")[:90]} → 답: '
        f'{(r["answer"] or "").replace(chr(10), " ")[:40]}' for r in rows[:DECISION_HEADS_MAX])
    if len(rows) > DECISION_HEADS_MAX:
        heads += f'\n  - (외 {len(rows) - DECISION_HEADS_MAX}건 — 이슈 페이지 참조)'
    addr = f'{iid}.{rows[0]["seq"]}'
    states = [s for (s,) in conn.execute("SELECT state FROM merge_request WHERE issue_id=?", (iid,))]
    if _merge_already_landed(conn, iid):
        launch = f"이 판은 이미 머지됐다 — `--dep`·`--tags` 없이 등록하고 {bin_}/issue-launch <새 번호> 로 띄워라"
    elif any(s in tracker.MERGE_OPEN_STATES for s in states):
        launch = f"`--dep {iid} --tags wait:merge` 를 붙여라"
    else:
        launch = (f"이 판에 기다리는 머지 요청이 없다 — 머지할 브랜치를 (다시) 올릴 거면 `--dep {iid} --tags wait:merge` "
                  f"를 붙이고, 머지할 것이 없으면 `--dep`·`--tags` 없이 등록하고 {bin_}/issue-launch <새 번호> 로 띄워라")
    # 머지 큐에 오른(대기·도는 중·머지됨) 판에는 「이 판에서」 답을 더 얹지 못한다 — 후속으로 돌린다(리뷰 I3).
    queued = any(s in (*tracker.MERGE_OPEN_STATES, "merged") for s in states)
    fix_here = ("  ① 「이 판에서 이어서 고친다」 답이면 — 이 판은 이미 머지 큐에 올라 더 얹지 못한다. "
                "②처럼 후속으로 등록하고 그 번호를 남겨라.\n" if queued else
                "  ① 「이 판에서 이어서 고친다」 답이면 이 브랜치에서 고친 커밋을 남겨라:\n"
                f'     {bin_}/issue-log {iid} "{tag} {addr} → 이 판: <커밋>"\n')
    return (f"「등록」이나 「이 판에서」로 답한 판 밖 등록 물음 {len(rows)}건에 처리 줄이 없다 — "
            f"#{iid} 를 닫지 않았다.\n{heads}\n"
            "답대로 처리했는지가 이슈에 안 남으면 그 발견은 묻힌다(#1595·#1597 다섯 건). 결정마다:\n"
            + fix_here +
            "  ② 「등록」 답인데 아직 등록 안 했으면 등록하고 그 번호를 남겨라"
            f"(「머지 뒤 바로 띄운다」 답이면 {launch}):\n"
            f'     {bin_}/issue-new "<제목>" --size <S|M|L> --body-file <본문.md>\n'
            f'     {bin_}/issue-log {iid} "{tag} {addr} → #<새 번호>"\n'
            "  ③ 이미 등록했거나 다른 이슈가 덮으면 그 번호만 남겨라:\n"
            f'     {bin_}/issue-log {iid} "{tag} {addr} → #<번호>"\n'
            "  ④ 답을 받은 뒤 하지 않기로 했으면 사유를 남겨라:\n"
            f'     {bin_}/issue-log {iid} "{tag} {addr} → 안 함: <사유>"\n'
            "그리고 같은 명령으로 다시 닫아라.")


def _session_close_refusal(iid, route):
    """세션이 사람 화면 완료 길을 부르면 거절 페이지 (409, html, "") — 사람 요청이면 None(이슈 #1491).

    사람 완료 길(상태 폼·사이드바·편집 폼·후속 등록의 원 이슈 완료·판정 칸 「안 함」)은 리포트 없이 닫을 수
    있어야 해서 닫기 게이트(리포트 0건·미응답 결정·종료 유형·판 밖 등록 물음) 밖이다. 그 길을 세션이
    `bin/console post` 로 부르면 게이트를 통째로 건너뛰었다. 세션 판별은 `auth.session_caller()` —
    `bin/console` 이 붙이는 호출자 표식이다. #1488(API 부분 갱신의 done 400)과 같은
    이유로 게이트를 한 벌 더 두지 않고 거절해 정본 길 하나(`issue-close`)로 보낸다. 아무것도 쓰기 전에 부른다."""
    if not auth.session_caller():
        return None
    bin_ = cli_bin_for(auth.current())
    return 409, ui.page("이슈", ui.alert(
        "세션은 이 길로 이슈를 닫지 못한다",
        f"{route} 은 사람 화면 완료 길이라 닫기 게이트(리포트·미응답 결정·종료 유형) 밖이다 — "
        f"#{iid} 를 닫지 않았고 아무것도 바꾸지 않았다(이슈 #1491).",
        f'닫기는 {bin_}/issue-close {iid} "<한 줄 요약>" --end <완료|절단|인계> · '
        f'후속 인계는 {bin_}/issue-followup {iid} "<제목>" --body-file <잔여.md>')
        + _back_card(iid), active="/issues"), ""


def _session_hold_refusal(iid, was, to) -> str:
    """세션이 이슈를 보류로 바꾸려 하면 거절 글, 아니면 ''(이슈 #20018). 보류는 사람만 세운다 — 세션이 기다리는 것은 날짜나
    사건이고, 보류로 두면 아무도 다시 안 띄운다. 앞 상태(`was`)가 이미 보류면 거는 것이 아니다(편집 폼은 지금 상태를 되보낸다).
    상태를 바꾸는 네 길(`issue set`·상태 폼·사이드바·편집 폼)이 아무것도 쓰기 전에 부른다."""
    if to != "hold" or was in (None, "hold") or not disposition.from_session():
        return ""
    return f"보류는 사람만 세운다 — #{iid} 를 바꾸지 않았다(이슈 #20018). 기다리는 것이면 {resvact.followup_hint(iid)}"


def _hold_refused_page(iid, why):
    return 409, ui.page("이슈", ui.alert("세션은 보류를 걸지 못한다", why) + _back_card(iid), active="/issues"), ""


def _register_ask_gate(conn, iid, form, action, as_json=False):
    """사람이 이슈를 완료로 옮기기 **전** 경고(이슈 #1473). 통과면 None, 아니면 경고 페이지 (200, html, "").

    판 밖 등록 물음(`tracker.register_asks`)이 답 없이 남았을 때만 선다 — 다른 미응답 결정까지
    세우면 사람의 한 탭 완료가 매번 막힌다(그 버튼은 #107 이래 결정 게이트 밖이다). 막지는 않는다:
    「그래도 완료」 한 번이면 지난다(`confirm_register=1` 로 같은 폼을 다시 보낸다). 아무것도 쓰지
    않는다 — 되물음은 취소할 수 있는 질문이라, 여기서 뭔가 바뀌어 있으면 「취소했는데 절반은 됐다」가 된다.

    `as_json` 이면 경고 화면 대신 (200, `{"ok": false, "page": true, "asks": {"n", "title"}}`, "") 다(이슈 #20621) — `n` 은 남은
    물음 수, `title` 은 첫 물음의 제목 한 줄(120자에서 자른다)이다. 화면이 옮겨 가기 전에 무엇이 남았는지 말한다."""
    if _f(form, "confirm_register") == "1":
        return None
    row = tracker.get(conn, iid)
    if row is None or row["state"] == "done":
        return None
    reg = tracker.register_asks(tracker.unanswered_decisions(conn, iid))
    if not reg:
        return None
    if as_json:
        title = reg[0]["title"].strip().split("\n")[0][:120]
        return 200, json.dumps({"ok": False, "page": True, "asks": {"n": len(reg), "title": title}}, ensure_ascii=False), ""
    rows = "".join(
        '<div class="row"><div class="row-main"><div class="row-detail">'
        f'{ui.esc((e["text"] or "").replace(chr(10), " ")[:200])}</div></div></div>'
        for e in reg)
    # 까닭을 적은 닫기는 그 칸을 보이는 채로 같은 초안 이름에 묶는다(이슈 #20683) — 숨은 칸으로 되실으면 닫힌 뒤에도 까닭의 초안이 기기에 남는다
    keep = _f(form, "draft") if _f(form, "draft").startswith("close-why:") and _f(form, "why") else ""
    resubmit = "".join(ui.hidden(k, v) for k, vs in form.items()
                       if k not in ("token", "confirm_register", "draft", *(("why",) if keep else ())) for v in vs)
    # 끝난 방식을 실은 상태 폼은 web/closeask.js 가 보낸다 — 닫은 뒤 가는 목록에서도 10초 안에 되돌릴 수 있게(이슈 #20619). 까닭을 적은 닫기는 되돌릴
    # 칸이 없어(`handle_state`) 보통 폼이다
    ask = action == "state" and _f(form, "end") and not _f(form, "why") and _f(form, "stay") != "1"
    to = f' data-close-ask="{ui.esc(ui.addr(safe_back(_f(form, "back"))))}"' if ask else ""
    body = (ui.alert(f"판 밖 등록 물음 {len(reg)}건이 답 없이 남았다",
                     "이대로 완료하면 이 발견들은 등록되지 않은 채 묻힌다 — 결정 대기 화면에서도 빠진다.",
                     "이슈에서 보기 하나로 답한 뒤 닫아라 — 「기록만 남긴다」도 답이다.")
            + rows
            + f'<p class="meta"><a href="{ui.base()}/issues/{iid}">{ui.icon("chat")} 이슈에서 답하기</a></p>'
            + f'<form action="{ui.base()}/issues/{iid}{"/" + action if action else ""}" method="post"{to} style="margin:0"'
            + (f' data-draft="{ui.esc(keep)}" data-draft-redrawn' if keep else "") + ">"
            # 토큰은 화면 원천에서 다시 받는다 — 헤더 토큰으로 온 요청이면 폼 칸이 비어 「그래도 완료」가 403 이다(리뷰 Minor).
            + ui.hidden("token", auth.page_token()) + resubmit
            + ui.hidden("confirm_register", "1")
            + (f'<label>안 하는 까닭 <input name="why" type="text" maxlength="{WHY_MAX}" autocomplete="off" value="{ui.esc(_f(form, "why"))}"></label>' if keep else "")
            + '<div class="btns end"><button type="submit" class="btn sm danger">그래도 완료</button></div></form>'
            + (f"<script>{ui.CLOSEASK_JS}</script>" if ask else ""))
    return 200, ui.page("이슈", body + _back_card(iid), active="/issues"), ""


# 닫기 응답에 되비추는 합격선 길이(이슈 #494 A3). 전문이 아니라 **앞자락**이다 —
# 되비추기의 몫은 사람이 "아, 이 판이 이거였지" 하고 대조를 시작하게 하는 것이지
# 본문을 복제하는 것이 아니다(전문은 이슈 본문에 그대로 산다).
SCOPE_ECHO_MAX = 600
# 형제 이슈도 상한을 둔다 — 오래 굴린 프로젝트는 열린 이슈가 수십 건이라
# 목록만으로 프롬프트가 불어난다. 넘치면 건수와 프로젝트 URL 로 접는다.
PROMPT_SIBS_MAX = 5


@contextlib.contextmanager
def _conn_or_open(conn):
    """발사문의 절이 쓸 연결 — 받은 것은 그대로 쓰고 닫지 않는다. 안 받았으면 열고 닫는다."""
    if conn is not None:
        yield conn
        return
    with contextlib.closing(tracker.connect()) as own:
        yield own


def _files_block(iid, conn=None):
    """발사 프롬프트의 첨부 절(이슈 #70 4항 — '' 또는 '\\n첨부 파일…\\n').
    사람 글(설명·이름)은 감싸져 나온다 — 받는 자리가 또 감싸면 `{wd_curl}` 이 안 채워진다. 첨부를 올리는 목적이 "세션이 참고하라"는 것이라, 내려받기 명령을
    프롬프트에 그대로 싣는다. 조회 실패는 '' — 첨부가 없어도 발사는 되어야
    한다(_logs_block 과 같은 격리 원칙)."""
    try:
        with _conn_or_open(conn) as conn:
            rows = tracker.files_for(conn, iid)
    except sqlite3.Error:
        return ""
    return issue_file_view.prompt_block(iid, rows)


def _req_check_instr(row):
    """발사 프롬프트의 받는 사람 점검 지시 한 줄(이슈 #1975 설계 6.10) — 요건 이슈이고 점검이 한 번도 없을 때만,
    합격선(`same_issue_track`)이 있으면 `REQ_CHECK_INSTR_AFTER`, 없으면 `REQ_CHECK_INSTR_BEFORE`. 그 밖은 '' 라 요건
    밖 이슈의 프롬프트는 바이트 그대로다. 조회 실패도 '' — 지시가 빠져도 발사는 되어야 한다(`_files_block` 과 같은
    격리 원칙)."""
    rid = row.get("id") if row.get("is_req") else row.get("req_id")
    if not rid:
        return ""
    try:
        conn = tracker.connect()
        try:
            rounds = requirement.check_rounds(conn, row["id"])
        finally:
            conn.close()
    except sqlite3.Error:
        return ""
    if rounds:
        return ""
    instr = REQ_CHECK_INSTR_AFTER if same_issue_track(row.get("body")) else REQ_CHECK_INSTR_BEFORE
    return instr.format(req=rid)


# 후속을 딴 기록 줄의 머리 — `_current_handoff` 가 닫기 줄과 가른다(머리 `[인계]` 가 같다).
HANDOFF_MOVED_PREFIX = "[인계] 잔여를 후속 #"


def _current_handoff(iid, conn=None):
    """이어달리기 이번 회차의 인계문(이슈 #1674) — 가장 최근 `[잔여 본문]` 로그 행 `{"id", "body"}`, 없으면 None.

    그 뒤에 닫기 줄(`[완료]`·`[절단]`·`[인계]` — `tracker.END_KINDS` 머리)이 있으면 그 인계문은 이미 지나간 회차라 None 이다
    (닫힌 이슈를 다시 열어 띄운 발사가 옛 인계를 「이번 회차」로 받지 않게). 조회 실패는 None — 회차 절이 없어도 발사는
    된다(`_logs_block` 과 같은 격리 원칙). 본문은 로그에 저장된 그대로라 줄바꿈이 산다.
    화면에서 닫았다가 취소한 줄(`UNDO_LOG` 바로 앞의 `CLOSE_LOG_TAIL` 줄)은 닫기로 치지 않는다 — 회차가 이어진다(이슈 #20018).
    가장 최근 인계문을 **다른 팀원**이 썼으면 None 이다(이슈 #20519) — 「이 지시가 우선」 자리에 남의 글을 세우지 않는다. 그 줄은
    결정 로그 절에 감싸여 실린다."""
    import askcopy     # 함수 안 — `_logs_block` 과 같은 까닭
    try:
        with _conn_or_open(conn) as conn:
            entries = tracker.logs(conn, iid)
            me = askcopy.me(conn)
    except sqlite3.Error:
        return None
    ends = tuple(f"[{k}]" for k in tracker.END_KINDS)
    undone = 0                              # 아직 짝을 못 만난 취소 줄
    for e in entries:                       # 최근이 위
        text = e["text"] or ""
        if text == UNDO_LOG:
            undone += 1
            continue
        if undone and text.startswith(ends) and text.endswith(CLOSE_LOG_TAIL):
            undone -= 1
            continue
        # 「[인계] 잔여를 후속 #N 로 넘김」 은 후속을 딴 기록이지 닫기 줄이 아니다(부모를 안 닫는 길도 쓴다).
        if text.startswith(ends) and not text.startswith(HANDOFF_MOVED_PREFIX):
            return None
        if text.startswith(CONTINUE_BODY_TAG):
            if askcopy.other_writer(e, me):
                return None
            body = text[len(CONTINUE_BODY_TAG):].strip()
            return {"id": e["id"], "body": body} if body else None
    return None


def _logs_block(iid, lifted=None, conn=None):
    """발사 프롬프트의 결정 로그 절('' 또는 '\\n결정 로그…\\n'). 최근이 위
    (화면과 같은 순서), PROMPT_LOG_MAX 초과분은 건수만 밝힌다 — 세션은
    이슈 URL 로 전체를 볼 수 있다. 조회 실패는 '' — 로그가 없어도 발사는
    되어야 한다(_projects_context 와 같은 격리 원칙). 로그 텍스트의 개행은
    공백으로 접는다 — '- ' 불릿 목록의 행 구조가 남의 텍스트로 깨지지
    않게.

    **옛 회차 잔여 본문은 접는다**(이슈 #494 B4) — `[잔여 본문]` 행은 가장
    최근 것만 전문이고 그 앞 회차 것들은 `OLD_CONTINUE_BODY_KEEP` 자에서
    끊는다. 이어달리기는 회차마다 인계문 한 벌을 로그에 쌓으므로, 접지 않으면
    창 10행이 이미 실행된 옛 지시로 채워진다.

    **결정 재개 기록 행은 창을 채우지 않는다**(`DECISION_RESUME_LOG_PREFIX`,
    최종 리뷰 I-1) — 이 행들은 재개 판정의 기록이라 이슈 페이지에는 남지만,
    프롬프트 창을 차지하면 인계 본문이 밀려난다. 세션 대화 행
    (`sessionchat.LOG_TAG`, 이슈 #769 최종 리뷰 I-1)도 같은 까닭으로 뺀다 —
    보낼 때마다 건수와 우편 id 만 든 한 행이 쌓여 사용자의 결정 행을 밀어낸다.
    조정 사건 행(`coord.EVENT_LOG_TAG`, 이슈 #841)도 뺀다 — 조각마다 닫힘·머지가
    쌓여 조정 이슈의 결정 행을 밀어낸다. 조수 원장 갱신 행(`secretary_ledger.LOG_HEAD`, 이슈 #20111)도 뺀다.

    `lifted` 는 발사문이 「## 이번 회차」 절로 본문 앞에 올린 `[잔여 본문]` 행 id 다(이슈 #1674) — 그 행은 자리만 남기고
    전문은 싣지 않는다(같은 글이 두 번 실린다).

    다른 팀원이 쓴 팀 이슈 줄은 「자료로 읽는다」 머리로 감싼다(`prompt_log_text`, 이슈 #20519)."""
    import askcopy     # 함수 안 — `session_prompt` 의 tooltoken 과 같은 까닭
    import tooltoken
    try:
        with _conn_or_open(conn) as conn:
            entries = tracker.logs(conn, iid)
            ask = askcopy.row(conn, iid) if entries else None
            me = askcopy.me(conn) if entries else ""
    except sqlite3.Error:
        return ""
    if not entries:
        return ""
    lines, newest_body, shown = [], {True: True, False: True}, 0     # 가장 최근 잔여 본문인가 — 남이 쓴 것(True)과 내 것을 따로 센다
    for e in entries:
        if shown >= PROMPT_LOG_MAX:
            break
        text = e["text"].replace(chr(10), " ")
        if text.startswith(DECISION_RESUME_LOG_PREFIX):
            # 결정 재개 기록 행 — 이슈 페이지에는 남지만 창은 안 채운다
            # (최종 리뷰 I-1). 아래 (외 N건)이 이 행도 안 보여준 것으로 센다.
            continue
        if text.startswith(sessionchat.LOG_TAG):
            # 세션 대화 보내기·이어 깨우기 기록(이슈 #769 최종 리뷰 I-1) — 위와
            # 같이 이슈 페이지에만 남기고 창은 안 채운다.
            continue
        if text.startswith(coord.EVENT_LOG_TAG):
            # 조정 사건 행(이슈 #841) — 조각 사건이 창 10행을 채우면 사람의
            # 결정 행이 밀려난다.
            continue
        if text.startswith(secretary_ledger.LOG_HEAD):
            # 조수 원장 갱신 행(이슈 #20111) — 부탁마다 쌓여 임시 조수 결과와 사람 줄을 밀어낸다.
            continue
        if lifted is not None and e["id"] == lifted:
            text = f"{CONTINUE_BODY_TAG} (이번 회차 인계문 — 전문은 위 「이번 회차」 절)"
            newest_body[False] = False
        elif text.startswith(CONTINUE_BODY_TAG):
            # 가장 최근 잔여 본문만 전문, 나머지는 접는다(이슈 #494 B4).
            # entries 는 최근이 위라 처음 만나는 것이 이번 회차 인계문이다. 다른 팀원이 쓴 것은 내 것과 따로 세어 가장 최근 하나를
            # 전문으로 싣는다 — 그 인계문은 「이번 회차」 로 올리지 않으므로, 착지 재개가 내 머리 줄만 새로 남긴 뒤에도 여기서
            # 읽혀야 한다(이슈 #20519).
            theirs = bool(askcopy.other_writer(e, me))
            if not newest_body[theirs] and len(text) > OLD_CONTINUE_BODY_KEEP:
                cut = len(text) - OLD_CONTINUE_BODY_KEEP
                text = (f"{tooltoken.close_cut(text[:OLD_CONTINUE_BODY_KEEP], ' ')} "
                        f"…(옛 회차 잔여 본문 {cut}자 접음 — 이미 지나간 "
                        f"지시다, 전문은 이슈 페이지)")
            newest_body[theirs] = False
        lines.append(f'- {e["at"][:10]} {prompt_log_text(e, text, me, ask)}')
        shown += 1
    more = len(entries) - shown
    if more > 0:
        lines.append(f'(외 {more}건 — 이슈 페이지 참조)')
    return '\n결정 로그(최근이 위) — 이 판이 뜨기 전에 남은 줄(앞 판이 남긴 `[잔여]` 포함)은 이번 판의 처리 지침이다:\n' \
        + "\n".join(lines) + '\n'


# 팀 서버가 요청 동작의 팀원 글을 이 머리로 요청 이슈 로그에 쓴다(`server/asks.turn`) — 머리 → 그 글을 쓴 쪽(`server/asks.TURNS` 의
# 첫 칸: 받은 사람 `to`, 물은 사람 `from`). 그물 `tests/test_tool_prompt.py::test_note_heads_match_the_server`.
ASK_NOTE_WRITER = {askcard.NOTE_HEADS["ask_back"]: "to", askcard.NOTE_HEADS["resend"]: "from",
                   askcard.NOTE_HEADS["decline"]: "to", askcard.NOTE_HEADS["withdraw"]: "from"}


# 줄을 가르는 글자 전부(`str.splitlines` 기준) — 감싼 글 속에 남으면 남의 글이 자기 줄을 새로 열어 불릿이나 끝 줄을 흉내 낸다.
_LINE_SEP_RE = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")


def _wrapped_block(login, text):
    """불릿 줄 아래에 이어 붙일 감싼 덩이 — 머리·안내·글·끝 줄이 각자 줄이고 모두 두 칸 들여 쓴다. 글의 줄바꿈은 공백으로 접는다."""
    import tooltoken   # 함수 안 — `session_prompt` 와 같은 까닭
    wrapped = tooltoken.wrap_teammate(login, _LINE_SEP_RE.sub(" ", text).strip())
    return "\n".join("  " + ln for ln in wrapped.split("\n"))


def prompt_log_text(e, text, me, ask=None):
    """발사문에 실을 로그 한 줄의 글 — `e` 는 로그 행, `text` 는 그 행에서 지은 글, `me` 는 내 팀 로그인이다.

    팀원 요청 이슈의 팀원 글 줄은 `_wrap_ask_note` 가, 그 밖에 다른 팀원이 쓴 줄은 여기서 감싼다(이슈 #20519). 내 관제소가 쓴
    줄과 개인 이슈 줄은 `text` 그대로다. 글머리(`[결정]` 등)도 팀원이 쓴 글이라 감싼 덩이 안에 둔다."""
    noted = _wrap_ask_note(ask, text, e["by_login"])
    if noted != text:
        return noted
    import askcopy     # 함수 안 — `_logs_block` 과 같은 까닭
    who = askcopy.other_writer(e, me)
    return f"{TEAMMATE_LINE}\n{_wrapped_block(who, text)}" if who else text


TEAMMATE_LINE = "(다른 팀원이 쓴 줄)"


def _wrap_ask_note(ask, text, by=""):
    """요청 이슈(`ask` = 사본 행)의 팀원 글 줄이면 머리는 두고 글을 `tooltoken.wrap_teammate` 로 감싼다 — 쓴 사람은 글이 아니라
    로그 행의 쓴 사람(`by`), 모르면 사본 행(`to_login`·`from_login`)에서 읽는다(이슈 #20494 판 2 재리뷰 N-2). 그 밖은 `text` 그대로. 글의 줄바꿈 문자는 공백으로
    접어 감싼 덩이 안에서 불릿이나 끝 줄을 흉내 내지 못한다(`_wrapped_block`).
    덩이는 머리 줄·안내 줄·글·끝 줄이 각자 줄이고 불릿 줄 아래 두 칸 들여 써서 불릿 안에 머문다(판 3 Task 7)."""
    if ask is None:
        return text
    for head, side in ASK_NOTE_WRITER.items():
        if text.startswith(head):
            return f"{head}\n" + _wrapped_block(by or ask[f"{side}_login"], text[len(head):])
    return text


def _chat_block(iid):
    """발사 프롬프트의 채팅 절(이슈 #596) — 프롬프트 조각 `issue_chat`(⑨, 판 G)이 낸다. 등록이
    없거나(google 을 끈 설치) 조각이 던지면 '' — 채팅이 없어도 발사는 된다."""
    return prompt_pieces.issue_chat(iid)


# 상류 지침 상한(이슈 #107 1항) — PROMPT_LOG_MAX 와 같은 논거로 별도 상한.
# 조상 전 로그를 실으면 긴 사슬의 프롬프트가 본문보다 커진다.
PROMPT_UPSTREAM_MAX = 10


def _upstream_block(iid, conn=None):
    """발사 프롬프트의 상류 지침 절(이슈 #107 1항 — '' 또는 '\\n상류 지침…\\n').

    부모 사슬은 대개 이미 닫혀 있어 _projects_context 의 열린 형제 목록에 안
    뜨고, _logs_block 은 자기 로그만 실었다 — 상류의 미응답 결정·처리방향이
    세션에 닿는 자동 경로가 없어, #69 세션은 #47 로그에 있던 접속 정보를 못
    받고 ssh 차단 하나로 인계했다(2026-08-19 전수 점검 실측). 조상 없음·조회
    실패는 '' — 조상 없는 이슈는 종전 프롬프트와 바이트 동일해야 한다(전문
    등가 테스트가 고정한 성질, _logs_block 과 같은 격리 원칙). 다른 팀원이 쓴 줄은 `_logs_block` 처럼 감싼다(이슈 #20519)."""
    import askcopy     # 함수 안 — `_logs_block` 과 같은 까닭
    try:
        with _conn_or_open(conn) as conn:
            entries = tracker.upstream_guidance(conn, iid)
            asks = {a: askcopy.row(conn, a) for a in {e["issue_id"] for e in entries}}
            me = askcopy.me(conn) if entries else ""
    except sqlite3.Error:
        return ""
    if not entries:
        return ""
    lines = [f'- #{e["issue_id"]} {e["at"][:10]} '
             f'{prompt_log_text(e, e["text"].replace(chr(10), " "), me, asks[e["issue_id"]])}'
             for e in entries[:PROMPT_UPSTREAM_MAX]]
    more = len(entries) - PROMPT_UPSTREAM_MAX
    if more > 0:
        lines.append(f'(외 {more}건 — 부모 이슈 페이지 참조)')
    return ('\n상류 지침(부모 사슬의 미응답 결정·처리방향 — 이 사슬에 아직 '
            '유효한 맥락이다):\n' + "\n".join(lines) + '\n')


def _deps_block(iid, conn=None):
    """발사 프롬프트의 선행 절('' 또는 '\n선행 이슈…\n' — 이슈 #192).
    무선행·조회 실패는 '' — 종전 프롬프트와 바이트 동일(_upstream_block 계약)."""
    try:
        with _conn_or_open(conn) as conn:
            deps = tracker.deps_of(conn, iid)
    except sqlite3.Error:
        return ""
    if not deps:
        return ""
    lines = [f'- #{d["id"]} {d["title"]} — '
             + ("완료" if d["state"] == "done" else "미완")
             for d in deps]
    return ('\n선행 이슈(이 이슈가 기다리는 것 — 미완 선행에 걸린 부분은 '
            '착수 불가일 수 있다, 그 부분은 건너뛰고 보고하라):\n'
            + "\n".join(lines) + '\n')


def _said_block(iid, conn=None):
    """발사문의 「처리를 남길 사람 말」 절(이슈 #20836, `said.prompt_block`). 사람 글은 그 안에서 감싸고 명령은 `{wd_bin}` 을 담아
    `protect` 밖에 둔다. 조회 실패는 '' — 발사를 막지 않는다."""
    import said       # 함수 안 — said 가 이 모듈을 부른다
    try:
        with _conn_or_open(conn) as conn:
            return said.prompt_block(conn, iid)
    except sqlite3.Error:
        return ""


# ── 발사 전 이정표(이슈 #107 5항 b층) ──────────────────────────────────

# 이정표 발사 연타 가드 — once 세션은 issue_session 에 안 남아 결정 로그의
# [이정표 발사] 흔적이 유일한 근거다(REINTERPRET_GUARD_SEC 와 같은 논거).
MILESTONE_GUARD_SEC = 600
# 본문 안 이정표 구획 마커 — 헤더 문자열 매칭으로 자르면 사람이 쓴 비슷한
# 절이 날아간다. 마커 기반 교체만 한다.
MILESTONE_BEGIN = "<!-- 이정표:시작 -->"
MILESTONE_END = "<!-- 이정표:끝 -->"
MILESTONE_HEAD = "## 판 짜기(자동 산출)"
SCOPE_BEGIN = "<!-- 합격선:시작 -->"
SCOPE_END = "<!-- 합격선:끝 -->"
SCOPE_HEAD = "## 합격선"
# 합격선 기록 로그 — `handle_scope_api` 만 쓴다. 폭주 백스톱이 「세션 전에 박힌 합격선」을
# 이 로그의 시각으로 가린다(`_preregistered`) — 문구를 바꾸면 옛 로그가 안 잡힌다.
SCOPE_LOG = "[합격선] 이번 판 경계 기록"
# 합격선 제안의 두 칸(이슈 #1477) — 발사 프롬프트의 합격선 기록 지시 바로 뒤에 붙는다.
# 규칙 정본은 ~/.claude/notes/task-boundary.md 「합격선은 착수 시 닫는다」.
SCOPE_FIELDS_INSTR = (
    '- 고객 문서·고객 샘플·설계 판이면 합격선 제안에 「고객 실행 조건」(어느 에이전트·SDK·환경에서 쓰나)과 '
    '「피하고 싶은 방식」 두 칸을 채워라. 이슈 본문으로 못 채운 칸은 합격선 승인 전에 따로 묻고, '
    '승인되면 `--run "<조건>" --avoid "<방식>"` 로 함께 기록하라.\n')
# 받는 사람 점검을 합격선 승인 전으로(이슈 #1975) — 글은 설계
# `specs/2026-11-20-req-check-at-scope-1975-design.md` 의 인용문 그대로고, 넷 다 `{req}`(요건 번호) 자리 하나를 채운다.
# 6.8 — `handle_log` 가 승인 뒤 점검 결정을 거절할 때 돌려주는 글(로그도 결정도 안 남긴다).
REQ_CHECK_REFUSAL = (
    '결정을 올리지 않았다 — 받는 사람 점검에서 나온 것은 합격선 승인 결정 안에서만 묻는다. '
    '합격선이 승인된 뒤라면 문서·납품물 지적은 이 회차에 고치고, 기능 지적은 요건 로그 한 줄로 남긴다: '
    "`issue-log {req} '[받는 사람 점검 기능 지적 — 결정 안 올림] <요지>; <요지>'`. "
    '판 밖 등록이나 위임 처분으로 돌리지 않는다 — 이 판 밖에 닿는 지적도 요건 로그 한 줄이다. '
    '승인 전이면 물음을 합격선 승인 결정(제목 「합격선 승인」)에 갈림길로 싣는다. '
    '다시 올리기 전에는 결정 대기 표식(`issue-wait-decision`)을 달지 마라.')
# 6.9 — `handle_scope_api` 가 점검 없이 합격선을 기록한 요건 이슈에 덧붙이는 경고(거절하지 않는다).
REQ_CHECK_SCOPE_WARN = (
    'warn: 요건 #{req} 에 달린 이슈인데 받는 사람 점검 기록이 없다 — 받는 사람에게 보이는 것을 바꾸는 판이면 '
    '승인 전에 점검을 받는 것이 절차다(watchdog:session-report). 승인 뒤 점검은 결정을 올리지 못한다(등록은 됐다)')
# 6.10 — 발사 프롬프트(처리·설계)의 지시 한 줄. 점검이 한 번도 없는 요건 이슈에만, 합격선 유무로 둘 중 하나.
REQ_CHECK_INSTR_BEFORE = (
    '- 받는 사람 점검: 이 이슈는 요건 #{req} 에 달렸다. 이 판이 받는 사람에게 보이는 것을 바꾸면 합격선을 제안하기 '
    '전에 계획을 받는 사람 점검에 한 번 통과시키고, 그 물음을 합격선 제안과 승인 물음에 녹여라'
    '(절차: watchdog:session-report). 승인 뒤에는 점검에서 결정이 나오지 않는다.\n')
REQ_CHECK_INSTR_AFTER = (
    '- 받는 사람 점검: 이 이슈는 요건 #{req} 에 달렸고 합격선이 이미 승인됐다. 받는 사람에게 보이는 것을 바꾸면 '
    '일을 시작하기 전에 점검을 한 번 받아라. 문서·납품물 물음은 이 판에서 반영하고, 기능 물음은 결정으로 올리지 '
    '말고 요건 로그 한 줄로 남긴다(절차: watchdog:session-report).\n')
# 계획 원장(이슈 #841) — 정의는 `ledger`(순수 파서와 한 자리), 여기는 이정표·합격선과
# 나란히 보이게 재노출만 한다.
LEDGER_BEGIN = ledger.BEGIN
LEDGER_END = ledger.END
LEDGER_HEAD = ledger.HEAD


def _marker_line(body, marker, start=0):
    """줄 머리에 단독으로 선 표지 줄의 match(없으면 None) — 구획 표지 판정의 한 자리(이슈 #1676).
    백틱 안·문장 중간 인용은 구획이 아니다: 본문에서 처음 나온 글자로 찾으면 인용이 구획
    시작으로 읽혀 꼬리 합격선이 엉뚱하게 실리고, 재기록은 인용~끝 표지 사이 사람 글을 덮어쓴다.
    줄 끝 공백·CR 은 봐준다. 들여쓴 줄은 코드 블록이라 인정하지 않는다."""
    return re.compile(rf"^{re.escape(marker)}[ \t]*\r?$", re.M).search(body, start)


def _marked_span(body, begin, end):
    """(시작 표지 줄, 그 뒤 첫 끝 표지 줄) match 짝 — 짝이 안 서면 None."""
    b = _marker_line(body, begin)
    e = _marker_line(body, end, b.end()) if b else None
    return (b, e) if e else None


def _apply_marked(body, begin, end, head, text):
    """본문에 마커 구획을 넣거나 교체한 새 본문(순수). 마커 밖 본문은 바이트
    그대로 보존한다. 이정표(판 짜기)와 합격선이 같은 형식을 쓰므로 한 곳에
    둔다 — 두 벌로 두면 한쪽만 고쳐지는 드리프트가 난다."""
    body = body or ""
    block = f"{begin}\n{head}\n\n{text.strip()}\n{end}"
    span = _marked_span(body, begin, end)
    if span:
        b, e = span
        return body[:b.start()] + block + body[e.end():]
    if body.strip():
        return body.rstrip() + "\n\n" + block + "\n"
    return block + "\n"


# 받은 글 안에 남으면 안 되는 구획 표지 줄 전부(이슈 #2173) — 자기 구획 표지가 남으면 구획이 겹치고,
# 남의 표지가 남으면 본문에 엉뚱한 구획이 선다. 판정은 `_marker_line` 과 같은 잣대(줄 머리 단독)다.
_ALL_MARKERS = (MILESTONE_BEGIN, MILESTONE_END, SCOPE_BEGIN, SCOPE_END, LEDGER_BEGIN, LEDGER_END,
                secretary_ledger.BEGIN, secretary_ledger.END)


def marked_text(text, begin, end):
    """구획에 넣을 글을 고른다(순수, 이슈 #2173) → (글, 거절 사유|None). 글 맨 앞 줄과 맨 끝 줄이 이 구획의
    시작·끝 표지면 그 한 쌍을 벗긴다 — 설계 문서의 표지 블록을 `awk '/이정표:시작/,/이정표:끝/'` 로 뽑은 글이
    그대로 통한다. 벗긴 뒤에도 구획 표지 줄이 남으면 거절한다: 그대로 감싸면 다시 등록할 때마다 끝 표지가 쌓이고
    꺼낸 구획 글 맨 앞에 안쪽 시작 표지가 섞인다(2026-11-28 실측: 두 번 등록에 시작 2 · 끝 3)."""
    lines = (text or "").strip().split("\n")
    if (len(lines) >= 2 and _marker_line(lines[0], begin)
            and _marker_line(lines[-1], end)):
        lines = lines[1:-1]
    out = "\n".join(lines).strip()
    for m in _ALL_MARKERS:
        if _marker_line(out, m):
            return out, (f"글 안에 표지 줄 `{m}` 이 있다 — 표지 줄은 빼고 보낸다(맨 앞·맨 끝 한 쌍만 "
                         "서버가 벗긴다). 아무것도 바꾸지 않았다")
    return out, None


def _marked_section(body, begin, end):
    """마커 구획 안 텍스트(순수). 마커가 없거나 짝이 깨졌으면 '' — 파싱
    계층이 빈 문자열을 fail-open 으로 흘려보내게 한다."""
    span = _marked_span(body or "", begin, end)
    if not span:
        return ""
    b, e = span
    inner = body[b.end():e.start()].strip()
    # 구획 표제(`## …`)는 세대별 문구가 다르다 — 산출물 본문만 남겨 파싱
    # 계층이 표제 문구에 안 묶이게 한다.
    if inner.startswith("## "):
        inner = inner.split("\n", 1)[1] if "\n" in inner else ""
    return inner.strip()


# 표지 밖 손글씨 합격선 머리(이슈 #2006) — `#`~`######` 뒤 「합격선」으로 여는 줄. 들여쓴 줄은 코드 블록이라 안 잰다.
_HAND_SCOPE_RE = re.compile(r"^#{1,6}[ \t]*합격선", re.M)
# 펜스 코드 블록(``` 또는 ~~~) — 안의 「## 합격선」은 인용이라 손글씨 구획으로 세지 않는다.
_FENCE_BLOCK_RE = re.compile(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1[ \t]*$", re.M | re.S)
# 손글씨 합격선 경고 — 관제소가 읽는 것은 표지 구획뿐이라, 본문에 손으로 쓴 「## 합격선」은 이어붙이기·발사 꼬리에
# 안 잡히고 표지 구획과 둘이 되어 어느 쪽이 정본인지 흐린다(메모리 reference_cli_issue_session_launch).
HAND_SCOPE_WARN = ("warn: 본문의 표지 밖에 손으로 쓴 `합격선` 머리가 있다 — 관제소는 표지 구획(issue-scope 가 쓴 것)만 "
                   "읽는다. 손글씨 구획은 지우거나 이 기록과 같은 말인지 맞춰라(등록은 됐다)")


def handwritten_scope(body):
    """표지 구획 밖에 손으로 쓴 합격선 머리가 있나(순수, 이슈 #2006)."""
    body = body or ""
    span = _marked_span(body, SCOPE_BEGIN, SCOPE_END)
    if span:
        b, e = span
        body = body[:b.start()] + body[e.end():]
    return _HAND_SCOPE_RE.search(_FENCE_BLOCK_RE.sub("", body)) is not None


def has_scope(body):
    """이슈 본문에 이번 판 합격선 구획이 있나(이슈 #487)."""
    return _marker_line(body or "", SCOPE_BEGIN) is not None


def same_issue_track(body):
    """`issue-followup` 이 새 번호 없이 같은 이슈에 잇는 이슈인가 — 합격선 구획(이슈 #487)이나 판 장부(이슈 #1779
    D2-3)가 있다. 인계 갈래(`handle_handoff_api`)와 미응답 결정 닫기 거절문이 같은 잣대를 써야 한다 — 어긋나면
    거절문이 권하는 후속 등록이 자식을 안 만들어 같은 거절이 되풀이된다(#494 A1)."""
    return has_scope(body) or bool(pan_ledger.parse_ledger(body or ""))


def apply_scope(body, text):
    """본문에 합격선 구획을 넣거나 교체한 새 본문(순수). 착수 세션이 사용자
    승인 직후 한 번 부르고, 재호출은 덮어쓴다."""
    return _apply_marked(body, SCOPE_BEGIN, SCOPE_END, SCOPE_HEAD, text)


def scope_section(body):
    """본문에서 합격선 구획 안 텍스트를 꺼낸다(순수)."""
    return _marked_section(body, SCOPE_BEGIN, SCOPE_END)


def _scope_counts(row):
    """발사문이 이 이슈 본문의 합격선 구획을 합격선으로 치나 — 받은 팀원 요청 이슈는 치지 않는다. 그 본문은 팀원이 쓴 글이라
    구획 표지도 팀원이 넣었을 수 있다(이슈 #20494 판 2 재리뷰 N-1) — 기록 지시를 지우거나 꼬리가 그것을 합격선이라 부르면
    감싼 팀원 글이 다시 지시 자리에 선다. 본문은 통째 감싸 자료로만 싣는다(`tooltoken.wrap_for_prompt`)."""
    if not has_scope(row.get("body")):
        return False
    import tooltoken   # 함수 안 — `session_prompt` 와 같은 까닭
    return not tooltoken.is_teammate_ask(row)


def prompt_scope(row):
    """발사문 꼬리(`followup_block`)에 넘길 합격선 글 — `_scope_counts` 가 거짓이면 ''."""
    return scope_section(row["body"]) if _scope_counts(row) else ""


def has_milestone(body):
    return _marker_line(body or "", MILESTONE_BEGIN) is not None


def apply_milestone(body, text):
    """이슈 본문에 이정표 구획을 넣거나 교체한 새 본문(순수). 마커 밖 본문은
    바이트 그대로 보존한다. 저장 위치가 본문인 이유(#107 기본값 결정): 로그는
    한 줄 필드(개행이 접힘)라 다줄 이정표에 부적합하고, 본문은 발사 프롬프트에
    전문이 실린다."""
    return _apply_marked(body, MILESTONE_BEGIN, MILESTONE_END,
                         MILESTONE_HEAD, text)


def milestone_section(body):
    """본문에서 이정표(판 짜기) 구획 안 텍스트를 꺼낸다(순수). 마커가 없거나
    짝이 깨졌으면 '' — 파싱 계층(parse_plan_head 류)이 빈 문자열을 fail-open
    으로 흘려보내게 한다."""
    return _marked_section(body, MILESTONE_BEGIN, MILESTONE_END)


# 판 블록 헤더 — `### 판 k/N — <제목>` (제목 없음 허용: 판 1은 원본 제목 유지).
# 구분 대시는 em-dash·hyphen 둘 다 받는다(사람이 구획을 직접 고치는 계약 — Q3).
_PLAN_BLOCK_RE = re.compile(r"^###\s*판\s*(\d+)\s*/\s*(\d+)\s*(?:[—–-]\s*(.*))?$")


def parse_plan_head(text):
    """판 짜기 산출물 머리에서 (size, sessions)를 꺼낸다(순수 — spec §4).

    고정형 `크기: S|M|L`·`판수: N` 줄을 첫 판 블록 전까지 훑는다 — 블록 안의
    `크기:` 줄(판별 크기)을 머리로 오인하지 않기 위한 경계다. 비정형·결측은
    그 축만 None(fail-open — 구획 저장이 본래 기능, 파싱은 부가)."""
    size = sessions = None
    for line in (text or "").splitlines():
        if _PLAN_BLOCK_RE.match(line.strip()):
            break
        line = line.strip()
        if size is None and line.startswith("크기:"):
            v = line.split(":", 1)[1].strip().upper()
            if v in tracker.SIZES:
                size = v
        elif sessions is None and line.startswith("판수:"):
            v = line.split(":", 1)[1].strip()
            if v.isdigit() and int(v) >= 1:
                sessions = int(v)
    return size, sessions


def parse_split_plan(text):
    """판 짜기 산출물에서 판 블록 목록을 꺼낸다(순수 — spec §4·§5).

    반환: [{"k": 1.., "title": str, "size": str|None, "wait": str|None,
    "body": str}] — **블록 목록이 실행 정본이다**(리뷰 I3): 머리 `판수:`와
    개수가 어긋나면 블록이 이기고, 헤더의 `k/N` 번호는 표식일 뿐이라 무시하고
    등장 순서로 1..N 을 재부여한다(사람이 블록을 지워도 재번호 의무 없음).
    블록 0~1개는 빈 목록(분할 실행 불가 신호 — 한 판이면 분할이 아니다)."""
    blocks, cur = [], None
    for line in (text or "").splitlines():
        m = _PLAN_BLOCK_RE.match(line.strip())
        if m:
            cur = {"title": (m.group(3) or "").strip(), "size": None,
                   "wait": None, "lines": []}
            blocks.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("크기:") and cur["size"] is None:
            v = s.split(":", 1)[1].strip().upper()
            if v in tracker.SIZES:
                cur["size"] = v
        elif s.startswith("대기:") and cur["wait"] is None:
            v = s.split(":", 1)[1].strip()
            if v:
                cur["wait"] = v
        cur["lines"].append(line)
    if len(blocks) < 2:
        return []
    out = []
    for i, b in enumerate(blocks, 1):
        out.append({"k": i, "title": b["title"], "size": b["size"],
                    "wait": b["wait"],
                    "body": "\n".join(b["lines"]).strip()})
    return out


def _projects_context(row, conn=None):
    """(헤더, 꼬리 지침) — 연결 프로젝트 **전부**(2026-08-14 사용자 결정)를
    블록으로 잇는다. 헤더는 base 앞(맥락 → 이슈 → 지침 순서로 읽히게), 갱신
    지침은 base 의 지침 뒤 꼬리. 연결 없음·조회 실패는 ('','') — 프로젝트
    맥락이 없어도 발사는 되어야 한다(카드 격리와 같은 원칙)."""
    bin_ = "{wd_bin}"  # 발사문 — 실행기가 채운다(이슈 #1153)
    try:
        with _conn_or_open(conn) as conn:
            projs = tracker.projects_of_issue(conn, row["id"])
            if not projs:
                return "", ""
            blocks, keys = [], []
            for proj in projs:
                sibs = [r for r in tracker.issues_of_project(conn, proj["id"])
                        if r["state"] != "done" and r["id"] != row["id"]]
                blocks.append(_one_project_block(
                    proj, sibs, tracker.milestones(conn, proj["id"]),
                    tracker.persons(conn, proj["id"]),
                    files=tracker.project_files_for(conn, proj["id"])))
                keys.append(proj["key"])
    except sqlite3.Error:
        return "", ""
    lines = "\n".join(
        f'`{bin_}/project-brief set {k} <브리프파일>`'
        for k in keys)
    tail = (
        '\n이 작업으로 프로젝트의 현재 상태·다음 할 일이 바뀌었으면 마무리 때\n'
        f'{lines}\n'
        '로 브리프를 갱신하라(브리프 전문 재작성 — 이력은 판본이 남긴다).')
    return "".join(blocks), tail


def _one_project_block(proj, sibs, ms, ppl, files=()):
    """프로젝트 하나의 맥락 절 — 사람이 적은 칸은 여기서 `protect` 로 감싼다(명령 줄은 `{wd_bin}` 을 담는다)."""
    P = prompt_pieces.protect
    # 브리프 **전문은 안 싣는다**(이슈 #68 3항) — 상한이 4000자라 발사할 때마다
    # 프롬프트가 이슈 본문보다 커지는 일이 잦았고, 그 대부분은 이번 이슈와
    # 무관한 과거 판이다. 첫 줄(무슨 프로젝트인지)과 크기·읽는 법만 준다:
    # 판단에 맥락이 필요한 세션은 스스로 읽고, 필요 없는 세션은 안 읽는다.
    raw = proj["brief"].strip()
    if raw:
        brief = (f'브리프 첫 줄: {P(projects._first_line(raw))}\n'
                 f'전문({len(raw)}자)은 여기 안 싣는다 — 착수 전에 한 번 읽어라:\n'
                 f"  {{wd_bin}}/watchdog fetch '/projects/{proj['key']}/brief'")
    else:
        brief = "(브리프 없음 — 마무리 때 처음 채워라)"
    sib_lines = "\n".join(
        f'- #{r["id"]} {P(r["title"])} ({P(reserve.state_word(r))})'
        for r in sibs[:PROMPT_SIBS_MAX]) or "(없음)"
    if len(sibs) > PROMPT_SIBS_MAX:
        sib_lines += (f'\n(외 {len(sibs) - PROMPT_SIBS_MAX}건 — '
                      f'{OPS_SVC_BASE}/projects/{proj["key"]})')
    meta = ""
    if proj.get("app_id"):
        meta += f'appId: {P(proj["app_id"])}\n'
    # 브랜치(이슈 #124 1항) — 세션이 "어느 브랜치에서 작업하는지"를 발사
    # 시점에 안다. 빈 값은 줄 생략: 무프로젝트 프롬프트 바이트 동일 계약과
    # 같은 원칙(안 정한 것을 문구로 만들지 않는다).
    if proj.get("branch"):
        meta += f'브랜치: {P(proj["branch"])}\n'
    if ppl:
        names = ", ".join(f'{p["name"]}({p["role"]})' if p["role"] else p["name"]
                          for p in ppl)
        meta += f'담당·이해관계자: {P(names)}\n'
    if ms:
        spans = " · ".join(
            f'{m["label"]} {m["start"] + "~" if m["start"] else "~"}{m["due"]}'
            for m in ms)
        meta += f'일정: {P(spans)}\n'
    return (
        f'프로젝트 「{P(proj["name"])}」 맥락의 작업이다. '
        f'({OPS_SVC_BASE}/projects/{proj["key"]})\n'
        f'{meta}'
        '\n'
        '=== 프로젝트 브리프 (현재 상태·최근 결정·다음 할 일) ===\n'
        f'{brief}\n'
        '\n'
        '=== 이 프로젝트의 다른 열린 이슈 ===\n'
        f'{sib_lines}\n'
        # 프로젝트 첨부(이슈 #240 1항) — _files_block 과 대칭. 무첨부는 ''
        # 이라 종전 프롬프트와 바이트 동일(기존 테스트 고정).
        f'{project_file.prompt_block(proj["key"], files)}'
        '===\n'
        '\n')


# 세션 상태 → 알약. `claude agents --json` 의 state 값(실측: working·blocked·
# done)을 그대로 키로 쓴다. **blocked 는 '사람 차례'다** — 권한·질문에 막혀
# 답을 기다리는 상태라, 이걸 done 과 같은 색으로 두면 세션이 조용히 서 있는
# 것을 아무도 모른다.
SESSION_STATE_PILL = {
    "working": ("ok", "실행중"),
    "blocked": ("warn", "입력 대기"),
    "merge": ("idle", "머지 기다림"), "push": ("idle", "push 기다림"), "peer": ("idle", "세션 기다림"),      # 막혀 쉬지만 기계가 깨운다(`machinewait`)
    "perm": ("warn", "권한 요청"),       # agents 값이 아니라 열린 요청(`permask.open_by_sid`)이 정한다
    "done": ("idle", "완료"),
}


def session_pill(state):
    kind, label = SESSION_STATE_PILL.get(state, ("idle", state or "알 수 없음"))
    return ui.pill(kind, label)


def reg_status(reg, bg, sid=""):
    """등록부 행(`sessguard.registry_rows`) 가운데 이 세션(bg 또는 sid) — 없으면 None. 이슈 상세 머리 줄과 세션 칸
    알약이 같은 출처를 읽는다(이슈 #1487 결정 7·21). 맞추는 규칙은 `sessguard.live_bound` 와 같다."""
    if not reg or not bg:
        return None
    return next((x for x in reg if x["bg"] == bg or (sid and x["sid"] == sid)), None)


DESIGN_TURN_DONE = ("blocked", "done")     # 잡 state.json `state` — 턴을 끝낸 설계 회차(blocked = 사람 답 기다림으로 분류됨)


def design_round_done(conn, iid, s):
    """산 세션 `s`(`sessguard.live_bound` 의 행)가 이 이슈의 **최신 회차**이고 plan 모드 설계 회차인데, 계획 승인을 받은 뒤
    턴을 끝냈나(이슈 #1537). 설계 회차는 「승인 대기가 곧 이 판의 완료」라 턴 끝 보고를 물음으로 세우면 띄우기 단추가
    사라진다 — 참이면 머리 줄이 「설계 끝 — 구현 회차 띄우기」를 내고, 한 번 누름의 정지 단계가 이 세션을 쉬는 세션처럼
    멈춘다. 등록부 상태가 `busy`(일하는 중)이거나 잡 상태가 턴 끝이 아니면 거짓이다 — 사람이 다시 말을 걸어 도는
    세션을 멈추지 않는다. 대화 기록·잡 상태를 못 읽으면 거짓(지금처럼 물음으로 둔다)."""
    import sessionlist
    import transcript
    if (s.get("status") or "") == "busy":     # `shell`·`waiting` 은 통과 — 턴 끝은 잡 상태와 대화 기록으로 가른다
        return False
    rows = tracker.sessions_for(conn, iid)      # 새것부터
    if not rows or (rows[0].get("bg_id") or "") != (s.get("bg") or "") or rows[0].get("perm_mode") != "plan":
        return False
    try:
        job = sessionlist.job_state(s.get("bg") or "")
        if not isinstance(job, dict) or job.get("state") not in DESIGN_TURN_DONE:
            return False
        path = transcript.path_sure(s.get("sid") or rows[0].get("claude_sid") or "")
        if not path:
            return False
        tail = transcript.tail_rows(path)     # 512KB 꼬리 — 승인 뒤 큰 출력이 쌓여 승인이 밀려나면 거짓(옛 갈래, 안전한 쪽)
        return transcript.plan_approved(tail) and not transcript._held(tail)
    except Exception:  # noqa: BLE001 — 판정 재료를 못 읽으면 지금 갈래 그대로
        return False


def with_perm_asks(conn, reg):
    """등록부 행들에 열린 권한 요청 표식(`perm`)을 단 새 목록 — 세션 칸 알약의 재료다. 등록부를 못 읽었으면(None) 그대로."""
    if not reg:
        return reg
    import permask
    asks = permask.open_by_sid(conn)
    return [dict(r, perm=r.get("sid") in asks) for r in reg]


def reg_word(status):
    """등록부 상태 → 화면 말. `idle` 만 「쉬는 중」이고 나머지(`busy`·`shell`·`waiting`·빈 값)는 「일하는 중」이다 —
    `sessguard.live_bound` 의 `busy` 판정과 같다(이슈 #1487 빈칸 2)."""
    return "쉬는 중" if status == "idle" else "일하는 중"


# 세션 이름 속 회차 낱말 `K회`(이슈 #1994) — 앞뒤가 공백·끝이어야 한다(「3회차」·「x3회y」는 아니다).
_NAME_ROUND = re.compile(r"(?:^|\s)(\d+)회(?:\s|$)")


def _round_in_name(label, iid, n):
    """이 행 이름이 제 회차를 이미 말하나 — 이름이 이 이슈 `#iid` 로 시작하고 그 안의 `K회` 가 행 번호 n 과 같을 때만.
    옛 규칙이 남긴 겹친 이름(`#N 4회` 두 줄), 다른 이슈의 이름(커밋으로 붙은 남의 세션), 늦게 붙어 K 가 어긋난 행은
    아니다 — 그런 행은 「N회차 · 」 접두가 겹침을 풀어 준다(리뷰 Important 1)."""
    m = re.match(rf"#{int(iid)}(?:\s|$)", label or "")
    k = _NAME_ROUND.search(label or "") if m else None
    return bool(k and n and int(k.group(1)) == int(n))


def _session_row(iid, token, r, agents, issue_title, n=None, reg=None):
    """세션 한 행 — 회차 이름이 그 회차 대화로 가는 링크, 둘째 줄이 상태·때·발사 옵션, 오른쪽이 「끝남」이나 「세션 끝내기」다
    (이슈 #20621 결정 11). 웹 터미널 링크(「터미널」·「답하기」)는 걷었다(이슈 #2395).

    `n` 은 이 행의 회차(오래된 것부터 1) — 행 이름 앞에 「N회차 · 」를 붙인다(이슈 #1487 결정 21). 이름에 이미
    `K회` 가 들었으면(관제소·이어달리기가 지은 `#N … K회 …`) 붙이지 않는다(이슈 #1994). `reg` 는 등록부의
    산 세션 행들이다 — 이 세션이 거기 살아 있으면 알약은 등록부 말(「일하는 중」·「쉬는 중」)이고 머리 줄과 같다.
    등록부에 없거나 못 읽었으면(None) 알약은 지금처럼 `agents` 상태다.

    `agents`: bg id → agents 행(dict). None 이면 조회 실패라 상태 말을 생략한다.
    2026-08-14 tmux → bg 전환(이슈 #25) 이후 실행 키는 `bg_id` 다. bg_id 가
    없는 옛 행(tmux 시절)은 조작 버튼 없이 기록으로만 남긴다 — 그 tmux 세션들은
    이미 죽었고, 되살릴 방법도 없다.

    '한 줄 보내기'는 뺐다. tmux send-keys 로 pane 에 글자를 밀어 넣던 것이라
    tmux 가 없으면 성립하지 않고, `claude` CLI 엔 대응하는 명령이 없다(실측:
    attach·logs·stop 뿐). 세션에 글을 넣는 길은 대화 면이다."""
    label = r["tmux"]
    bg_id = r.get("bg_id") or ""
    badge = ""
    finished = False
    live = reg_status(reg, bg_id, r.get("claude_sid") or "")
    if agents is not None:
        row = agents.get(bg_id) if bg_id else None
        if _agent_dead(row):
            row = None                  # 막힌 채 끝난 세션은 목록에 없는 세션과 같다(이슈 #20150)
        badge = session_pill(row["state"]) if row else ui.pill("idle", "종료됨")
        # 끝난 세션엔 종료 버튼을 안 그린다(이슈 #106 3항) — 누를 데가 없는
        # 버튼은 조작 수단이 아니라 오해다("아직 도나?"). 판정은 뱃지와 **같은
        # 자리**에서 낸다: agents 에 없거나 막힌 채 끝났거나(종료됨) 상태가 done(완료).
        # `agents is None`(조회 실패)이면 현행 유지 — 모르는 상태에서 조작
        # 수단을 빼앗지 않는다. `done` 한 가지만 보는 화이트리스트인 것도
        # console._finished 와 같은 이유다(모르는 상태는 안 끝난 것으로).
        #
        # 트립와이어(독립 리뷰 I-4): `agents == {}` 는 "조회 성공·세션 없음"
        # 으로 분류돼 이 이슈의 **모든** 세션에서 버튼이 사라진다. 그 빈
        # 목록이 CLI 출력 드리프트 때문이면 콘솔에 남는 종료 수단이 0개가
        # 된다. 그래도 `row is None` 을 빼지 마라 — 사용자가 신고한 케이스가
        # 바로 그것(agents 에 없는 '종료됨' 세션)이라, 빼면 수리가 무의미해
        # 진다. 빈 목록을 '모름'으로 접는 길도 막혀 있다: 대화형 세션 행은
        # id 가 없어 정상적으로 버려지므로(claude_run.agents_argv 주석) "배열은
        # 있는데 파싱 결과가 빈" 상태가 드리프트의 신호가 못 된다. 드리프트가
        # 실제로 나면 세션 목록 자체가 통째로 비어 눈에 띄고, `claude stop`
        # 은 ssh 로 남는다 — 그 값을 치르기로 한 판단이다(#106 결정 로그).
        # 목록에 없어도 이 기기 등록부에 산 세션이면 안 끝났다 — 목록은 60초까지 낡은 것일 수 있어(`console._agents_shown`,
        # 이슈 #20027) 배치가 방금 띄운 세션이 아직 없다. 그때 알약만 「일하는 중」이고 「세션 끝내기」가 없는 줄을 만들지 않는다.
        finished = live is None if row is None else row.get("state") == claude_run.DONE_STATE
    if live is not None:
        # 권한 요청(이슈 #20020) — `perm` 은 열린 요청이 있는 세션의 행에 상세가 단다(`with_perm_asks`)
        import transcript
        if live.get("perm") or transcript.perm_wait(live["status"], live.get("waiting_for")):
            badge = session_pill("perm")
        else:
            badge = ui.pill("idle" if live["status"] == "idle" else "ok", reg_word(live["status"]))
        if live.get("lost"):            # 닿지 않는 PC 의 세션은 도는지 모른다(이슈 #20676)
            badge = ui.pill("idle", f"{pcmark.UNKNOWN} · {pcmark.lost_short(live['pc']) or live['pc']}")
        elif live.get("pc"):
            badge = f'{pcmark.label(live["pc"])} {badge}'
    # 발사 직후 agents 조회가 실패했으면 claude_sid 가 비어 있다 — 살아 있는
    # 목록에 그 세션이 있으면 여기서 채운다(화면이 스스로 낫는다).
    sid = r.get("claude_sid") or ""
    if not sid and agents and bg_id in agents:
        sid = agents[bg_id]["sid"]
    # 대화는 이 이슈의 대화 면 그 회차 자리(`/issues/<id>/talk#s-<sid8>`, 이슈 #2245)다 — 세션 제공자(`sessionref`)의
    # 기록 화면이 아니다. sid8 은 대화 면 실의 열쇠와 같다(bg, 없으면 sid 앞 8자 — `talkflow.threads`). 둘 다 없으면 링크
    # 없음. sid 는 uuid 라고 믿을 수 없어 quote 한다(`verdict.session_bits` 와 같다). `issue_title` 인자는 옛
    # `/ai?q=<제목>` 링크의 재료였다 — 호출부 호환으로 남긴다.
    sid8 = bg_id or sid[:8]
    link = f'{int(iid)}/talk#s-{ui.esc(urllib.parse.quote(sid8, safe=""))}' if sid8 else ""      # `/issues/` 뒤 꼬리
    right = ""
    if bg_id and not finished:
        right = (f'<form action="{ui.base()}/issues/{iid}/session/kill" method="post" class="ses-kill" '
                 'onsubmit="return confirm(\'이 세션을 끝낼까요? 대화 기록은 남습니다\')">'
                 f'{ui.hidden("token", token)}{ui.hidden("bg_id", bg_id)}'
                 '<button type="submit" class="btn sm danger"'
                 + ui.tip("도는 세션을 끝낸다 — 대화 기록은 남는다")
                 + f'>{ui.icon("stop_circle")} 세션 끝내기</button></form>')
    elif finished and live is None:
        right, badge = '<span class="ses-end">끝남</span>', ""
    # 발사 옵션 박제값을 행에 그대로 낸다(이슈 #70 2항) — "그때 effort 뭐로
    # 띄웠지"를 DB 를 열지 않고 화면에서 본다. 없는 값(옛 행의 빈 model 등)은
    # 생략한다. 위험 플래그(skip_perms)는 종전 표기(#45 리뷰 Minor) 유지.
    opts = []
    model = ui.driver_mark(r.get("driver")) + ui.esc(r.get("model") or "")
    if model:
        opts.append(model.strip())
    if r.get("effort"):
        opts.append(f'effort {ui.esc(r["effort"])}')
    if r.get("perm_mode"):
        # 이 글자가 곧 "설계까지만 띄운 세션" 표기다(이슈 #197)
        opts.append(f'{ui.esc(r["perm_mode"])}(설계만)')
    if r.get("ctx_max"):
        opts.append(f'맥락 {int(r["ctx_max"])}%')
    if r.get("notify"):
        opts.append("알림")
    if bg_id:
        opts.append(ui.esc(bg_id))
    if r.get("skip_perms"):
        opts.append('<b class="danger">권한 확인 생략</b>')
    # 이름이 제 회차(`#iid … K회`, K == n)를 이미 말하면 접두를 안 붙인다 — 「3회차 · #N 3회 …」처럼 같은 수가 두 번
    # 선다(이슈 #1994). K 가 행 번호와 다르면 접두를 둔다(`_round_in_name`).
    rnd = f"{int(n)}회차 · " if n and not _round_in_name(label, iid, n) else ""
    name = ui.esc(rnd + (label or ""))
    tag, attr = ("a", f' href="{ui.base()}/issues/{link}"') if link else ("span", "")
    return (f'<div class="ses"><{tag} class="ses-t"{attr}><span class="ses-n" title="{name}">{name}</span>'
            f'<span class="ses-m">{badge + " " if badge else ""}{" · ".join([ui.ts(r["created"])] + opts)}</span></{tag}>'
            f'{right}</div>')


def _sessions_list(iid, token, rows, agents, issue_title, reg=None):
    """세션 행 목록. `agents` 가 None 이면(console 의 조회 실패) 상태 말을
    생략한다 — 화면 전체를 막지 않고 그 부분만 빠뜨린다. `reg` 는 등록부의 산 세션 행들(`_session_row`)."""
    if not rows:
        return '<p class="ses-none">띄운 적 없다</p>'
    # 최근 SESSIONS_SHOW 개만 편다(이슈 #802) — rows 는 새것부터(tracker.sessions_for).
    # 오래됐어도 살아 있는 세션(agents 에 있고 done 도 막힌 채 끝난 것도 아니다)은 편 쪽에 둔다:
    # 끄거나 이어 볼 대상이 접이 안에 숨으면 안 된다. 조회 실패(None)면 모르니
    # 접지 않는다.
    def _alive(r):
        a = (agents or {}).get(r.get("bg_id") or "")
        if reg_status(reg, r.get("bg_id") or "", r.get("claude_sid") or "") is not None:
            return True
        return bool(a) and a.get("state") != "done" and not _agent_dead(a)
    shown, folded = [], []
    for i, r in enumerate(rows):
        (shown if agents is None or i < SESSIONS_SHOW or _alive(r)
         else folded).append(r)
    nth = {id(r): len(rows) - i for i, r in enumerate(rows)}     # 새것부터 → 회차(오래된 것이 1)
    out = "".join(_session_row(iid, token, r, agents, issue_title, n=nth[id(r)], reg=reg)
                  for r in shown)
    more = ""
    if folded:
        more = ('<details class="ifo" data-keep="sessmore"><summary>'
                f'<span class="msr x" aria-hidden="true">expand_more</span>이전 세션 {len(folded)}</summary><div class="sess">'
                + "".join(_session_row(iid, token, r, agents,
                                       issue_title, n=nth[id(r)], reg=reg) for r in folded)
                + '</div></details>')
    return f'<div class="sess">{out}</div>{more}'


def _attach_form(token, iid, sessions, agents):
    """돌고 있는 세션을 이 이슈에 붙이는 폼(이슈 #378) — 폰에서도 되는 입구.

    입구가 `bin/issue-attach`(셸) 하나뿐이면 폰에서는 붙일 길이 없다. 여기가
    같은 알맹이(`_attach_core`)를 부르는 화면 쪽 문이다.

    막힌 채 끝난 세션(`_agent_dead`)은 도는 세션이 아니라 후보가 아니다.
    이미 이 이슈에 붙은 세션은 후보에서 뺀다 — 다시 붙여도 멱등이지만, 고를
    수 있으면 사람이 "안 붙었나"로 읽는다. `agents` 가 None(조회 실패)·빈
    dict(도는 세션 없음)면 폼 자체를 안 낸다: 빈 드롭다운은 '도는 세션이
    없다'가 아니라 '붙일 수 있는 게 없다'로 읽혀 두 사실을 뭉갠다
    (목록에 늘 붙어 있으면 표식이 신호가 아니라 배경이 된다).

    **출처(origin)는 폼에 없다.** `handle_attach_form` 이 "attach" 로 박는다 —
    사람이 고를 수 있으면 `launch` 가 들어가 손으로 띄운 세션이 무인 정리·판정
    큐·`last_launch_session` 에 섞인다(`_attach_core` 머리말의 400 검사가 막는
    바로 그 값). 화면은 애초에 그 값을 만들지 않는다.

    `agents` 는 `console.live_agents()` 가 낸 **{bg id: 행}** dict 다
    (`_sessions_list`·`_session_row` 와 같은 모양) — `dispatch.agents()` 의
    목록이 아니다."""
    if not agents:
        return ""
    mine = {(s.get("bg_id") or "") for s in sessions}
    cands = [(bg, a) for bg, a in agents.items() if bg and bg not in mine and not _agent_dead(a)]
    if not cands:
        return ""
    # 최근 시작한 세션이 위 — 방금 띄운 것을 붙이는 게 가장 잦은 쓰임이다.
    # `startedAt` 은 epoch ms **문자열**(claude_run.parse_agents)이라 자릿수를
    # 먼저 본다: 맨 문자열 비교는 자릿수가 다른 순간 순서를 뒤집는다.
    cands.sort(key=lambda kv: (len(str(kv[1].get("startedAt") or "")),
                               str(kv[1].get("startedAt") or "")),
               reverse=True)
    opts = [(bg, f'{(a.get("name") or bg)[:44]} · {bg}') for bg, a in cands]
    return ('<details class="ifo">'
            '<summary><span class="msr x" aria-hidden="true">expand_more</span>돌고 있는 세션 붙이기</summary>'
            f'<form action="{ui.base()}/issues/{iid}/attach-form" method="post">'
            + ui.hidden("token", token)
            + _select("bg_id", opts, "")
            + '<div class="btns end"><button type="submit" class="btn sm ghost"'
            + ui.tip("이미 도는 세션을 이 이슈의 회차로 잇는다 — 세션을 새로 "
                     "띄우지 않는다")
            + f'>{ui.icon("attach_file")} 붙이기</button></div>'
            '</form></details>')


def _launch_textarea(row, mode="do"):
    """발사 폼의 프롬프트 textarea. 일반 이슈는 방향 `mode` 의 발사 전문(`session_prompt`)을 미리 채운다.

    일반 이슈는 그린 전문의 지문(`prompt_base`)을 hidden 칸으로 함께 싣는다(이슈 #847) — 전문에
    이슈 로그 최근 10줄이 실려, 다시 그린 전문과 견주면 화면을 연 뒤 로그가 한 줄만 늘어도 손대지
    않은 칸이 편집본으로 읽힌다. 「손대지 않았나」는 그린 시점의 지문으로 가린다.

    조정 이슈(이슈 #841)는 비워 둔다 — 발사는 현재 조정자 호출이고 여기 적은 글만 사람 말로
    간다(`handle_session_launch`). 전문을 채우면 「손대지 않았나」를 다시 그린 전문과 비교해
    가려야 하는데, 전문에 이슈 로그 최근 10줄이 실려 화면을 연 뒤 로그가 한 줄만 늘어도 손대지
    않은 전문 전체가 「사용자가 보냄」으로 조정자에게 간다."""
    if coord.is_coord(row):
        return ('<textarea name="prompt" rows="8" '
                'placeholder="이슈 조정자에게 보낼 말 — 비우면 부르기만"></textarea>')
    # 미리보기는 세션이 받을 글(`fill_machine` 을 거친 글)을 보인다 — 개인 모드 화면 불변(이슈 #1153).
    # 지문도 보인 글로 잰다 — 제출되는 것이 이 글이다. 다른 PC 가 있으면 자리표시를 채우지 않고 보인다(이슈 #20676): 어느 PC 에서 뜰지
    # 아직 모르고, 이 PC 의 명령 자리가 적힌 글을 고쳐 보내면 거기서 안 돈다. 채우는 것은 띄우는 PC 다
    text, raw = session_prompt(row, mode), pcmark.far()
    if not raw:
        text = prompt_pieces.fill_machine(text)
    return ('<textarea name="prompt" rows="8" placeholder="세션 프롬프트">'
            f'{ui.esc(text)}</textarea>'
            + ui.hidden("prompt_base", _prompt_digest(text)) + (ui.hidden("prompt_raw", "1") if raw else ""))


def _edited_raw(row, text):
    """자리표시가 안 채워진 폼에서 사람이 고친 글 → 보낼 발사문. 발사문에 있던 자리표시는 띄우는 PC 가 채우게 두고, 사람이 적은 `{wd_…}` 는 적은
    글자 그대로 가게 감싼다. 둘은 뒤따르는 글로 가른다(`prompt_pieces.protect_new`) — 발사문의 명령 줄을 옮기거나 복사한 것은 발사문의 것이다."""
    return prompt_pieces.protect_new(text, _prompts(row))


def _prompts(row):
    """이 이슈의 발사문(자리표시를 안 채운 것) — 방향마다 하나."""
    return [session_prompt(row, m) for m in dict.fromkeys(("do", *defaults.SESSION_MODES))]


def _untouched(form, row, text):
    """폼의 글 칸을 안 고쳤나 — 비었거나, 지금 그린 전문과 같거나, 그린 때의 지문(`prompt_base`)과 같다."""
    base = session_prompt(row) if _f(form, "prompt_raw") == "1" else prompt_pieces.fill_machine(session_prompt(row))
    seen = _f(form, "prompt_base")
    return bool(not text or text == base.strip() or (seen and _prompt_digest(text) == seen))


_PLACE_WORD = {"wd_bin": "명령 폴더", "wd_dir": "관제소 코드 폴더", "wd_ctx": "맥락을 재는 명령", "wd_home": "상태 폴더", "wd_curl": "콘솔을 부르는 명령"}


def _console_text_page(conn, iid, row, form, text, pick, origin=None):
    """고친 글에 관제소 PC 의 자리가 적혀 있는데 다른 PC 에 뜰 참이면 그 자리를 바꿀지 묻는 화면, 아니면 빈 글(이슈 #20676). 거기에는 그 자리가 없어
    명령이 하나도 안 돈다. 자리표시를 채워 보인 폼에서 고친 글과, 안 채운 폼에 그런 글을 붙인 것이다. 말없이 바꾸지 않는다: 바뀔 곳을 글에 표시해 보이고
    누르면(`to_places=1`) 같은 폼을 다시 받는다. 저장소를 이 폼에서 정하는 이슈는 그 저장소로 뜰 자리를 묻는다. 발사문에 본디 있던 것(이슈 본문의 경로)은 세지 않는다. 그 자리에서 그린 답이라 기기의 초안은 뜰
    때까지 남는다. 다른 PC 가 없으면 SQL 이 없다."""
    try:
        pc = sessguard.launch_pc(conn, iid, pick, repo=_f(form, "repo").strip() if sessguard.has_far() and not repos.repo_key_for(conn, iid) else None)
    except sessguard.RegistryError:
        return ""                       # 못 읽었다는 말은 뒤의 가드가 한다
    if not pc or _untouched(form, row, text):
        return ""
    found = prompt_pieces.console_places(text, _prompts(row))
    if not found:
        return ""
    many, marked, at = {}, "", 0
    for a, b, name in found:
        many[name, text[a:b]] = many.get((name, text[a:b]), 0) + 1
        marked += ui.esc(text[at:a]) + f'<mark style="background:var(--mark-bg);color:var(--text)">{ui.esc(text[a:b])}</mark>'
        at = b
    marked += ui.esc(text[at:])
    act, back_href, back_label, active, noun = origin or _issue_origin(iid)

    stop = _f(form, "stop_first") == "1"           # 쉬는 세션을 멈추고 띄우던 폼이면 단추가 그렇게 말한다

    def again(label, cls, **over):
        f = {**form, **{k: [v] for k, v in over.items()}}
        return (f'<form action="{ui.addr(ui.esc(act))}" method="post" style="margin:0">' + ui.hidden("token", _f(form, "token")) + _resubmit(f)
                + "".join(ui.hidden(k, _f(f, k)) for k in ("quick", "fold", "stop_first", "pf_seen", "pf_force", "repo") if _f(f, k))
                + f'<button type="submit" class="btn sm{cls}">{ui.icon("restart_alt" if stop else "play_arrow")} '
                  f'{ui.esc(("멈추고 " if stop else "") + label)}</button></form>')

    rows = "".join(f'<div class="row"><div class="row-main"><div class="row-detail" style="overflow-wrap:anywhere">{_PLACE_WORD[n]} '
                   f'{ui.esc(v)} — {k}곳</div></div></div>' for (n, v), k in many.items())
    return ui.page(noun, ui.alert(f"아직 {pc} 에 띄우지 않았다", f"고친 글에 관제소 PC 의 자리가 적혀 있다. {pc} 에는 그 자리가 없어 이대로는 명령이 안 돈다")
                   + f'<div class="card"><div class="card-head"><span class="card-title">{ui.esc(pc)} 의 자리로 바뀔 것</span></div>{rows}'
                     '<p class="meta">아래 글에 표시한 곳만 바뀌고 나머지는 적은 그대로 간다. 고른 PC 와 모델도 그대로다</p>'
                     '<div class="btns end" style="flex-wrap:wrap">'
                   + again("관제소 PC 에 그대로 띄우기", " ghost", pc=dispatch.CONSOLE_PC)
                   + again(f"{pc} 의 자리로 바꿔 띄우기", "", pc=pc, to_places="1") + '</div></div>'
                   + '<div class="card"><div class="card-head"><span class="card-title">고친 글</span></div>'
                     f'<pre style="margin:0;font:inherit;white-space:pre-wrap;overflow-wrap:anywhere">{marked}</pre></div>'
                   + _back_card(iid, back_href, back_label), active=active)


def _coord_form_fields(token, row, back, dflt):
    """조정 이슈 발사 폼의 칸(이슈 #841 최종 리뷰 I-2) — 세션 카드와 이슈 상세 머리 줄 아래 접이(이슈 #1487 결정 11)가
    같이 쓴다. 발사는 현재 조정자 호출이라 서버(`handle_session_launch` 의 조정 갈래)는 글(prompt)과 model·effort 와
    돌아갈 곳(back)만 읽는다. 방향·권한 모드·컨텍스트 상한·세 체크박스는 읽지 않는다 — 조정자는 `coord._launch_new` 가
    늘 권한 확인 생략(skip_perms=True)으로 띄우고 권한 모드를 안 주므로, 카드에 그리면 「권한 확인 생략」을 끄고 plan 을
    골라도 생략으로 뜨는 거짓 조작이 된다. 읽는 칸만 그린다. 토큰은 콘솔이 핸들러 앞에서 읽는다."""
    return (ui.hidden("token", token)
            + ui.hidden("back", back)
            + _launch_textarea(row)
            + "".join(_launch_selects(coord.default_model(dflt["launch.model"]), dflt["launch.effort"]))
            + '<p class="meta">띄우기는 이슈 조정자 호출이다 · 모델·effort 는 새 세대를 띄울 때만 '
              '쓰인다 · 이슈 조정 세션은 늘 권한 확인 생략으로 뜬다</p>'
            + '<div class="btns"><button type="submit" class="btn wide"'
            + ui.tip("이슈 조정자를 부른다 — 적은 글은 사람 말로 가고, 비우면 부르기만 한다")
            + f'>{ui.icon("play_circle")} 이슈 조정자 부르기</button></div>')


class LaunchPcs(NamedTuple):
    """띄우기 자리가 말할 PC 의 사실(이슈 #20676). `home` 은 안 고르면 뜰 다른 PC(관제소 PC 면 빈 글), `why` 는 거기에 지금 못 띄우는 까닭,
    `wall` 은 어느 PC 를 골라도 못 띄우는 까닭(앞의 띄우기가 됐는지 모른다, 앞 회차의 PC 가 닿지 않는다)이다. `opts` 는 「PC」 칸의 보기
    `(폼 값, 이름, 못 고르는 까닭)` 이고 세션을 받는 다른 PC 가 없으면 비어 칸이 안 선다. `note` 는 빼 둔 PC 인데도 `home` 인 까닭이다. `said` 는 `home` 인
    까닭(「덜 바쁘다」)이고 `auto` 는 앞 회차를 잇는 것이 아니라 지금 고른 것인가다. `full` 은 갖출 것이 모자라거나 자리가 다 찬 PC 의 말 `{폼 값: "모자란 것 2(git 이름이 없다) · 자리가 다 찼다 4/2"}` 이다 —
    사람이 고르면 그래도 뜨므로 잠그지 않는다."""
    home: str = ""
    why: str = ""
    wall: str = ""
    opts: tuple = ()
    note: str = ""
    said: str = ""
    auto: bool = False
    full: dict = {}

    @property
    def named(self):
        """단추 이름에 넣을 PC — 저절로 고른 것이면 빈 글이다. 부하 따라 단추 글이 바뀌지 않게."""
        return "" if self.auto else self.home

    @property
    def goes(self):
        """「w1 — 덜 바쁘다」 — 안 고르면 지금 어디에 왜 뜨나."""
        return " — ".join(x for x in (self.home or CONSOLE_PC_NAME, self.said) if x)

    @property
    def blocked(self):
        """한 번 누름이 못 띄우는 까닭 — 빈 글이면 띄울 수 있다."""
        return self.wall or self.why


CONSOLE_PC_NAME = "관제소 PC"


def launch_pcs(conn, iid, rows=None):
    """이 이슈의 띄우기 자리가 말할 `LaunchPcs`, 다른 PC 가 없으면 None — 그때는 SQL 도 등록부 읽기도 없다. 판정은 누른 뒤의 것과 같은
    함수다(`sessguard.launch_pc`·`far_block`, `dispatch.pick_pc`, `repos.launch_cwd`). `rows` 는 이미 읽은 산 목록이다. 못 읽으면 None 이다 —
    그 말은 등록부 알림과 누른 뒤의 가드가 한다."""
    try:
        if not sessguard.may_block():
            return None
        rows = sessguard.registry_rows() if rows is None else rows
        with tracker.hand_press(preview=True):
            wall = sessguard.far_block(conn, iid, rows, pick=dispatch.CONSOLE_PC)
            spot = sessguard.launch_spot(conn, iid)
            home = spot.pc
        names = [r["name"] for r in pcs.rows(conn) if r["jobs"] == "session" and r["ssh"] != "local"] if sessguard.has_far() else []
        if home and home not in names:
            names.append(home)
        with tracker.hand_press(preview=True):
            opts = ((dispatch.CONSOLE_PC, CONSOLE_PC_NAME, _pc_why(conn, iid, dispatch.CONSOLE_PC)),
                    *((n, n, _pc_why(conn, iid, n)) for n in names)) if names else ()
            full = sessguard._by_facts(conn, iid, rows, lambda pick, f, _tags, key: _short_of(pick, f, repos.repo_key_for(conn, iid) if key is None else key)) if names else {}
        off = home and (r := pcs.get(conn, home)) is not None and pcs.is_off(r, time.time())
    except sessguard.RegistryError:
        return None
    return LaunchPcs(home, spot.hold if spot.firm else next((w for v, _n, w in opts if v == home), ""), wall, opts,
                     f"{repo_state.josa(home, '은', '는')} 빼 둔 PC 지만 이 이슈의 앞 회차가 거기서 돌아 이어서 띄울 수 있다" if off else "",
                     spot.why, bool(spot.why) and spot.why != sessguard.LAST_WHY, full)


def _short_of(pick, f, key):
    """고를 수는 있지만 저절로는 안 고를 PC 들의 말 — 갖출 것이 모자라거나 자리가 찼다. 저절로 고르는 것과 같은 셈(`pcpick`)이다. `key` 는 저장소다."""
    import pcready              # 함수 안 — 다른 PC 가 있을 때만 쓴다
    out = {}
    for pc in ("", *f.far) if f.far else ():
        said = []
        if pc:
            lacks = list(pick.lacks(pc, key).values())
            bad = [i["text"] for i in lacks if i["level"] == "block"]
            good, why = (not lacks, "") if key in ("", repos.NO_REPO) else pcready.takes(pc, key)
            if bad:
                said.append(f"모자란 것 {len(lacks)}({bad[0]})")
            elif not good:
                said.append(f"갖췄는지 모른다({why or lacks[0]['text']})")
        if f.shut(pc):
            said.append(f"자리가 다 찼다 {f.live(pc)[0]}/{f.row(pc)['session_slots']}")
        if said:
            out[pc or dispatch.CONSOLE_PC] = " · ".join(said)
    return out


def _far_unread():
    """`launch_pcs` 의 None 이 「다른 PC 가 없다」가 아니라 「못 읽었다」인가."""
    try:
        return sessguard.may_block()
    except sessguard.RegistryError:
        return True


def _pc_why(conn, iid, pc):
    """`pc` 를 골라도 못 띄우는 까닭(PC 이름으로 시작한다), 띄울 수 있으면 빈 글."""
    try:
        at = dispatch.pick_pc(conn, pc, iid)
        if why := sessguard.away_why(at) or sessguard.leaving_hold(conn, iid, at):
            return why
        repos.launch_cwd(conn, iid, executor_id=at or "local")
    except repos.UndecidedRepo:
        return ""                       # 저장소를 고르는 것은 다른 칸의 일이다
    except repos.NoLaunchRepo as e:
        return str(e) if pc != dispatch.CONSOLE_PC else f"{CONSOLE_PC_NAME} 에서 못 띄운다 — {e.why or e}"
    return ""


def _form_pc(form):
    """폼에서 고른 PC 의 값, 안 골랐거나 「저절로 고른다」면 빈 글."""
    pc = _f(form, "pc")
    return "" if pc == dispatch.AUTO_PC else pc


_PC_AFTER = re.compile(r"^(?:(?:그래도|지금|멈추고) )*")


def at_pc(label, pc):
    """띄우는 단추의 이름에 뜰 PC 를 넣는다 — 「그래도 다시 띄우기」 → 「그래도 w1 에 다시 띄우기」. `pc` 가 빈 글이거나 관제소 PC 면 그대로다."""
    if not pc or pc == dispatch.CONSOLE_PC:
        return label
    cut = _PC_AFTER.match(label).end()
    return f"{label[:cut]}{pc} 에 {label[cut:]}"


def shut_word(pc=""):
    """못 띄우는 동안 목록의 띄우기 자리에 서는 말 — 누르면 까닭이 있는 이슈로 간다."""
    return f"{pc} 에 지금 못 띄운다" if pc else "지금 못 띄운다"


def launch_marks(conn, iids, key_of):
    """목록의 띄우기 자리가 읽을 칸 → {이슈: {`launch_pc`, `launch_shut`, `launch_unsure`}}(이슈 #20676). `launch_pc` 는 단추 이름에 넣고 함께 보낼 다른
    PC(앞 회차를 잇는 곳이다. 관제소 PC 거나 저절로 고른 곳이면 빈 글), `launch_shut` 은 못 띄우는 말(띄울 수 있으면 빈 글), `launch_unsure` 는 그것이 앞의 띄우기 때문인가(됐는지 모른다, 보내는 중이다)다. 판정은
    이슈 머리 줄과 누른 뒤의 가드와 같은 함수(`sessguard.launch_spots`, `repos.launch_path`)이고 이슈가 몇이든 한 번 읽는다. `key_of(이슈)` 는 그 이슈의
    저장소 키다. 다른 PC 가 없으면 SQL 없이 빈 사전이고, 어디에서 도는지 못 읽으면 모두 잠근다 — 모르는 것을 다시 띄우라고 하지 않는다."""
    iids, out, folder = list(iids), {}, {}
    try:
        spots = sessguard.launch_places(conn, iids)
        far = bool(spots) and sessguard.has_far()
    except sessguard.RegistryError:
        return {i: {"launch_pc": "", "launch_shut": shut_word(), "launch_unsure": False} for i in iids}
    for iid, (spot, away) in spots.items():
        pc, auto = spot.pc, bool(spot.why) and spot.why != sessguard.LAST_WHY
        shut, unsure = "", away.kind == "unsure"
        if away.why:
            shut = re.sub(r"세션 \S+ 를 ", "", away.why.split(" — ")[0]) if unsure else shut_word(pc if pc == away.pc else "")
        elif pc or far:             # 관제소 PC 도 다른 PC 가 있으면 폴더를 묻는다 — 머리 줄이 잠근다
            at = key_of(iid), pc or "local"
            if at not in folder:
                folder[at] = _no_folder(conn, *at)
            shut = shut_word(pc) if folder[at] else ""
        out[iid] = {"launch_pc": "" if auto else pc, "launch_shut": shut, "launch_unsure": unsure}
    return out


def _no_folder(conn, key, pc):
    """저장소 `key` 의 세션을 `pc` 에서 못 띄우나. 「안 정함」은 까닭이 아니라 고를 일이다."""
    try:
        repos.launch_path(conn, key, executor_id=pc, make=False)
    except repos.UndecidedRepo:
        return False
    except repos.NoLaunchRepo:
        return True
    return False


PC_ASK = "PC 를 고른다"
PC_AUTO = "저절로 고른다"
AUTO_GOES = "저절로 고르면"      # 폼의 칸에서는 고른 PC 곁에 서므로 「지금은」이라 하면 고른 곳으로 읽힌다


def _pc_field(p):
    """발사 폼의 「PC」 칸 — 처음 값은 「저절로 고른다」이고 그러면 어디에 왜 뜨는지가 칸 아래에 선다. PC 이름을 처음 값으로 보내면 그 사이 답이 바뀐 때 사람이
    고른 것으로 적힌다. 못 띄우는 PC 는 잠긴 보기로 서고 까닭이 칸 아래에 선다. 저절로 뜰 곳이 그러면 값 없는 첫 보기로 서서(`required`) 다른 PC 를 골라야 보낼 수 있다. 쓰던 글이 고른 PC 가 그새 잠겼거나 없어졌을 때도 같다(`data-draft-must`, `web/keep.js`)."""
    if p is None or not p.opts:
        return ""
    here = p.home or dispatch.CONSOLE_PC
    head = f'<option value="" disabled selected>{PC_ASK}</option>' if any(v == here and why for v, _n, why in p.opts) else ""
    opts = f'<option value="{dispatch.AUTO_PC}"{" disabled" if head else " selected"}>{PC_AUTO}</option>' + "".join(
        f'<option value="{ui.esc(v)}"{" disabled" if why else ""}>{ui.esc(name)}{"" if why or v not in p.full else " — " + ui.esc(p.full[v])}</option>' for v, name, why in p.opts)
    whys = "".join(f'<span class="pc-why">{ui.esc(why)}</span>' for why in dict.fromkeys(("" if head else f"{AUTO_GOES} {p.goes}", p.note, *(w for _v, _n, w in p.opts))) if why)
    return ('<div class="pc-f"><label class="f">PC<select name="pc" required data-draft-must="' + PC_ASK + '">' + head + opts + '</select></label>' + whys + '</div>')


def pc_radios(p, form_id, label):
    """머리 줄의 「뜰 PC」 — 지금 뜰 곳과 까닭, 「바꾸기」를 펴면 고를 PC 들이다. 라디오는 머리 줄 폼(`form_id`)의 `pc` 칸이고, 고르면 `web/launch.js` 가 단추
    이름과 이 줄의 글을 따라 바꾼다. 고른 것은 이번 한 번만 듣는다. `label` 은 PC 를 안 넣은 단추 이름이다. 세션을 받는 다른 PC 가 없으면 빈 글."""
    if p is None or not p.opts:
        return ""
    home, said = p.home or CONSOLE_PC_NAME, p.said or p.note
    line = f'<span class="pc-gl">뜰 PC</span> <b class="pc-gn">{ui.esc(home)}</b> <span class="pc-gw">{ui.esc(p.why or said)}</span>'
    if p.wall:
        return f'<div class="pc-go"><div class="pc-gt">{line}</div></div>'

    def one(v, name, sub, off, to, why):
        on = v == dispatch.AUTO_PC and not off
        return (f'<label class="pc-gr{" off" if off else ""}"><input type="radio" name="pc" form="{ui.esc(form_id)}" value="{ui.esc(v)}"{" checked" if on else ""}{" disabled" if off else ""}'
                f' data-pc-pick data-lab="{ui.esc(at_pc(label, p.named if v == dispatch.AUTO_PC else v))}" data-to="{ui.esc(to)}" data-why="{ui.esc(why)}"><b>{ui.esc(name)}</b>'
                f'<span class="w">{ui.esc(sub)}</span></label>')
    rows = one(dispatch.AUTO_PC, PC_AUTO, p.why or f"지금은 {p.goes}", bool(p.why), home, said) + "".join(
        one(v, name, re.sub(rf"^{re.escape(name)} ?(이|가|은|는) ", "", why) or p.full.get(v) or "세션을 띄울 수 있다", bool(why), name, f"{PICKED_WHY} — 이번 한 번만") for v, name, why in p.opts)
    return (f'<details class="pc-go" data-keep-tab="pc-go" data-fresh-ok><summary class="pc-gt">{line} <span class="pc-gc">바꾸기{ui.icon("expand_more")}</span></summary>'
            f'<div class="pc-gp" role="radiogroup" aria-label="띄울 PC">{rows}</div></details>')


def launch_fold(token, row, opts, *, stop_first=False, pf_seen="", dflt=None, stop_bits=None, repo=None, pick=None):
    """이슈 상세 머리의 접이 「옵션 바꿔 띄우기」(이슈 #1487 결정 5·11, 대응표) — 뿌리 `<details class="lfold">`.

    머리 줄(`nx-line`)은 조각 다시 받기로 통째 바뀌므로 이 접이는 그 **밖**(띄울 차례면 줄 바로 다음, 아니면 ⋯ 안 — `next_view.fold_out`)에 선다 — 안에
    두면 고치던 글이 날아간다. 칸은 옛 작성칸 탭의 발사 폼 그대로이고 처음 값은 머리 줄 옵션 줄과 같은
    `manual_launch_opts`(`opts`)다. 폼은 머리 줄 단추와 같은 한 번 누름(`quick=1`, 그린 경고 종류 `pf_seen`)이고
    `fold=1` 을 더 싣는다 — 그려지지 않은 경고를 서버가 만나면 머리 줄 302 대신 고친 값을 되싣는 발사 전 확인 화면
    (`_preflight_page`)을 낸다(302 로 돌아가면 접이가 처음 값으로 다시 그려져 고친 글·모델이 버려진다).
    `stop_first` 면(쉬는 산 세션이 있다) 제출 단추가 테두리 빨강 「멈추고 이 옵션으로 띄우기」이고 `stop_first=1` 을
    싣는다. 「판부터 짜기(지금은 안 띄움)」는 이 접이 안의 따로 된 폼이다.

    조정 이슈는 머리 줄에 「띄우기」가 없고 접이에 지금의 「이슈 조정자 부르기」 폼이 그대로 든다(결정 11) —
    `opts` 를 보지 않는다.

    stop_bits: `next_view.stop_bits` 의 (폼 속성, 네이티브 확인) — 「멈추고 이 옵션으로 띄우기」도 머리 줄 단추와 같은
    확인 창(`web/launch.js`)을 거치고, 스크립트가 안 돌면 네이티브 확인이 그물이다.

    repo: `repo_pick.state` — 그 저장소에서 세션을 못 띄우면 제출 단추가 잠기고 까닭과 「바꾸기」가 옆에 선다(이슈 #20028). 다른 구동기의 모델을
    고르면 뜨는 저장소면 까닭만 서고 단추는 안 잠긴다(모델은 이 폼에서 고른다).
    `opts["pcs"]`(`launch_pcs`)가 있으면 「PC」 칸이 서고, 어느 PC 에도 못 띄우는 동안은 단추가 잠기고 그 까닭이 선다(이슈 #20676).
    pick: `repo_pick.launch_pick` — 「안 정함」 이슈면 폼 안에 저장소 라디오(칸 `repo`)가 서고, 미리 고른 것이 없으면 단추가 「저장소를 고르면
    띄운다」로 잠겼다가 라디오를 고르면 풀린다(`web/repopick.js`, 이슈 #20179 판 5 작업 4)."""
    iid = int(row["id"])
    places = (opts or {}).get("pcs")
    # 「PC」 칸이 서면 저장소의 까닭은 PC 마다 다르다 — 고를 PC 가 하나라도 있으면 안 잠근다
    lock = (not pick["pre"]) if pick is not None else (all(w for _v, _n, w in places.opts) if places and places.opts else
                                                       repo is not None and bool(repo_pick.blocked(repo)) and not (repo["repo"] and repo_pick.pickable(repo["repo"])))
    summary = (f'<summary>{ui.icon("expand_more")} 옵션 바꿔 띄우기</summary>')
    if coord.is_coord(row):
        return (f'<details class="lfold" data-coord>{summary}'
                f'<form class="lform" action="{ui.base()}/issues/{iid}/session" method="post" data-draft="launch:{iid}">'
                + _coord_form_fields(token, row, "", dflt or defaults.factory("launch"))
                + '</form></details>')
    o = opts
    mode = o.get("record_mode") or o["mode"]
    mode_field = ""     # 방향이 없는 이슈(조수·일반 대화)는 칸을 안 그린다 — 안 보낸 칸은 `_posted_mode` 가 설정값으로 채운다
    if o.get("takes_mode", True):
        mode_field = ('<div class="mode-f"><label class="f">방향'
                      + _select("mode", SESSION_MODE_OPTIONS, mode, f' aria-describedby="mode-why-{iid}"') + '</label>'
                      # 설명은 실제로 도는 방향의 것이다 — 권한 모드 plan 은 「설계까지」로 내린다(`web/modewhy.js` 도 같은 규칙)
                      + ui.mode_why(defaults.SESSION_MODE_HELP, launchmode.with_perm(mode, o["perm_mode"]), "mode",
                                    f"mode-why-{iid}", perm="perm_mode") + '</div>')
    model_sel, effort_sel = _launch_selects(o["model"], o["effort"])
    ctx = int(o["ctx_max"])
    ctx_opts = [(str(c), f"컨텍스트 상한 {c}%") for c in sorted(set(CTX_CHOICES) | {ctx})]
    stop_attr, onsubmit = (stop_bits or (' data-stop-first="1"', "")) if stop_first else ("", "")
    own = ("멈추고 " if stop_first else "") + "이 옵션으로 띄우기"
    if places is not None and places.wall:
        submit = (f'<button type="submit" class="btn sm rk-lock" disabled>{ui.icon("restart_alt" if stop_first else "play_arrow")} {own}</button>'
                  f'<span class="pc-why">{ui.esc(places.wall)}</span>')
    elif pick is not None and lock:
        submit = (f'<button type="submit" class="btn sm rk-lock" disabled data-pick-lock data-label="{ui.esc(own)}">'
                  f'{ui.icon("restart_alt" if stop_first else "play_arrow")} <span class="rk-lt">{ui.esc(repo_pick.LAUNCH_LOCKED)}</span></button>')
    elif lock:
        submit = (f'<button type="submit" class="btn sm rk-lock" disabled>{ui.icon("restart_alt" if stop_first else "play_arrow")} '
                  + ("멈추고 " if stop_first else "") + "이 옵션으로 띄우기</button>" + (repo_pick.launch_line(repo, REPO_CHANGE) if repo is not None else ""))
    elif stop_first:
        submit = ('<button type="submit" class="btn sm ghost nx-b risk" data-stop-first="1"'
                  + ui.tip("쉬는 세션을 멈추고 이 칸의 값으로 새 회차를 띄운다 — 확인을 한 번 거친다")
                  + f'>{ui.icon("restart_alt")} ' + (f'<span class="rk-lt">{own}</span>' if pick is not None else own) + '</button>')
    else:
        # 「안 정함」 이슈(미리 고른 것이 있다)의 글은 `.rk-lt` 에 든다 — 같은 화면에서 범위를 바꿔 미리 고름이 비면 스크립트가 잠근다(`web/repopick.js`, 판 6 작업 3)
        submit = ('<button type="submit" class="btn sm"'
                  + ui.tip("이 칸의 값으로 세션을 띄운다")
                  + f'>{ui.icon("play_arrow")} ' + (f'<span class="rk-lt">{own}</span>' if pick is not None else own) + '</button>')
    if not lock and pick is None and places is None and repo is not None and repo_pick.blocked(repo):
        submit += repo_pick.launch_line(repo, REPO_CHANGE)          # 지금 모델로는 못 뜬다. 다른 구동기의 모델을 고르면 뜬다
    # 다른 PC 가 있는데 못 읽어 칸이 안 섰다 — 쓰던 글이 고른 PC 를 「없어졌다」로 말하지 않게 한다(`web/launch.js`)
    unread = " data-pc-unread" if places is None and _far_unread() else ""
    form = (f'<form class="lform" action="{ui.base()}/issues/{iid}/session" method="post"{onsubmit} data-launch data-draft="launch:{iid}"{unread}'
            f' data-round="{int(o["round"])}" data-pf-seen="{ui.esc(pf_seen)}"{stop_attr}>'
            + ui.hidden("token", token) + ui.hidden("back", "")
            + ui.hidden("quick", "1") + ui.hidden("pf_seen", pf_seen) + ui.hidden("fold", "1")
            + (ui.hidden("stop_first", "1") if stop_first else "")
            + '<label class="f">세션이 받을 글' + _launch_textarea(row, o["mode"]) + '</label>'
            + '<div class="grid">'
            + mode_field
            + _pc_field(places)
            + '<label class="f">모델' + model_sel + '</label>'
            + '<label class="f">effort' + effort_sel + '</label>'
            + '<label class="f">권한 모드' + _select("perm_mode", SESSION_PERM_OPTIONS, o["perm_mode"] or "-")
            + '</label>'
            + '<label class="f">컨텍스트 상한' + _select("ctx_max", ctx_opts, str(ctx)) + '</label>'
            + '</div>'
            + '<label class="chk"><input type="checkbox" name="skip_perms" value="1"'
            + (" checked" if o["skip_perms"] else "")
            + '> <span><b class="danger">권한 확인 생략</b> — 세션이 명령마다 묻지 않고 실행한다. 권한 모드를 plan 으로 '
              '고르면 이 체크는 꺼진다</span></label>'
            + '<label class="chk"><input type="checkbox" name="notify" value="1"'
            + (" checked" if o["notify"] else "")
            + '> <span>폰 알림 — 세션이 막히거나 사슬이 끝까지 가면 폰으로 알린다</span></label>'
            + '<div class="acts" data-rk-part="fold">' + (repo_pick.launch_radios(repo, pick) if pick is not None else "") + submit
            + '<p class="meta">글을 손대지 않으면 방향에 맞는 전문으로 바꿔 보내고, 고쳤으면 고친 글을 그대로 보낸다. '
              '어디서 멈추는지는 어느 쪽이든 이 글 뒤에 따로 붙는다</p></div></form>')
    plan = (f'<form class="lplan" action="{ui.base()}/issues/{iid}/milestone-launch" method="post">'
            + ui.hidden("token", token)
            + '<button type="submit" class="btn sm ghost nx-b sec"'
            + ui.tip("고사양 모델이 분량을 재고 착수 계획이나 분할안을 먼저 본문에 붙인다 — 세션은 지금 띄우지 않는다")
            + f'>{ui.icon("checklist")} 판부터 짜기(지금은 안 띄움)</button></form>')
    return f'<details class="lfold">{summary}{form}{plan}</details>'


def _session_launch_card(token, row, sessions, agents,
                         back="/issues", dflt=None, parts="list", reg=None, alert="", extra=""):
    """세션 칸 — 상세 옆 칸의 세션 목록과 붙이기 폼(이슈 #20621 결정 11). `alert` 는 상태를 못 물었을 때의 알림이고 머리
    바로 아래 선다. `extra` 는 칸 끝에 끼우는 줄(채팅 가져오기 — `issue.chat_card` 조각)이다.

    parts: "list" 하나다. 작성칸 「세션에 보내기」 탭의 대화 패널(옛 "send", 이슈 #1080)은 대화 면
    (`/issues/<id>/talk`, 이슈 #2245)으로 옮겼다. 발사 폼은 이 카드에 없다 — 이슈 #1487(결정 5·대응표)이 머리
    줄 아래 「옵션 바꿔 띄우기」 접이(`launch_fold`)로 옮겼고, 카드 전부를 그리던 옛 `parts="all"` 갈래와 그 안의
    발사 폼은 화면 호출부가 없어 걷었다. `back`·`dflt` 는 호출부 호환으로 남긴 자리다.

    예약 발사(이슈 #142 2항)는 이슈 #354 에서 접었다 — 실사용이 0행이라 UI·핸들러·batch tick 호출을 걷어냈다
    (`launch_sched` 표 자체는 남겨 뒀다, tracker.py 참고)."""
    # `id="sessions"` — 계보 카드 「세션 보기·종료」의 착지 자리(이슈 #1964 판단 9). 카드에 보이는 변화는 없다
    return ('<section class="card isec" id="sessions" aria-labelledby="h-sessions"><div class="ish">'
            '<h2 class="card-title" id="h-sessions">세션</h2>'
            + (f'<span class="c">{len(sessions)}</span>' if sessions else "") + '</div>' + alert
            + _sessions_list(row["id"], token, sessions, agents,
                             row["title"], reg=reg)
            # 세션 대화(이슈 #769)는 대화 면(`/issues/<id>/talk`, 이슈 #2245)이 맡는다.
            + _attach_form(token, row["id"], sessions, agents)
            + extra + '</section>')


def _followup_form(token, row, extra=""):
    """후속 등록 폼(이슈 #30 2항) — 계보 카드 안, 또는 상세 작성칸의 「후속 등록」 탭(이슈 #1080). `extra` 는 단추 줄에 더 세울 것
    (작성칸의 「닫기」). 「이 이슈를 완료로 닫는다」 칸은 닫힌 이슈에 없다(이슈 #20621 답 12)."""
    return (f'<form action="{ui.base()}/issues/{row["id"]}/followup" method="post" data-draft="followup:{int(row["id"])}">'
            + ui.hidden("token", token)
            + '<input type="text" name="title" '
              'placeholder="후속 이슈 제목 — 잔여 작업 한 줄" autocomplete="off">'
            # 크기(이슈 #703 크기 게이트) — 기본 선택은 이 이슈 자신의 크기다
            # (미지정이면 M) — 대개 후속은 부모와 비슷한 크기라 매번 고르게
            # 하지 않는다. handle_followup 이 값이 비어도 M 으로 받는다.
            + _select("size", [(s, tracker.SIZE_LABEL[s]) for s in tracker.SIZES],
                     row["size"] or "M")
            + ('<label style="display:block;margin:6px 0">'
               '<input type="checkbox" name="close_parent" value="1" checked> '
               '이 이슈를 완료로 닫는다(후속 등록 = 인계)</label>' if row["state"] != "done" else "")
            + '<div class="btns"><button type="submit" class="btn wide"'
            + ui.tip("잔여 작업을 후속 이슈로 떼어 계보에 잇는다 — 등록만 한다. 등록하면 그 후속 이슈 화면으로 가고, 세션은 그 화면 맨 위 「띄우기」로 띄운다")
            + f'>{ui.icon("subdirectory_arrow_right")} 후속 등록</button>{extra}</div></form>')


# 사슬 상태 줄(이슈 #1947, spec 5.5)의 알약 색 — 끊김은 「사람이 손대야 하는 실패」라 `bad`(--danger)에 아이콘을 얹고(#1964 판단
# 21), 결정 기다림은 상세가 「답 대기」에 쓰는 색(timeline.py `warn`)을 그대로 쓴다. 예약은 강조색(이슈 #20018 시안 4절), 나머지는
# `idle`. 사슬 보기(`chain_view._pill`)도 이 표를 읽는다(#1956 D8).
# 지난 예약은 예약과 같은 날짜 아이콘에 색으로 가른다(이슈 #20018).
CHAIN_KIND_PILL = {"broken": ("bad", "warning"), "ask": ("warn", ""), "past": ("bad", "event"), "resv": ("acc", "event"),
                   "wait": ("acc", "event"),
                   "close": ("warn", "check_circle")}


def chain_pill(o):
    """사슬 갈래 → 알약 (색, 아이콘). 쉬는 이슈는 회차가 돌았으면 사람이 띄울 차례라 눈에 띄고, 아직 안 띄웠으면 회색이다."""
    if chain_state.round_ended(o):
        return "warn", "play_arrow"
    return CHAIN_KIND_PILL.get(o["kind"], ("idle", ""))


# 계보 카드 상태 블록(이슈 #1964, 시안 `specs/2026-11-19-lineage-card-mockups/decisions.md`)의 낱말과 꼴.
CHAIN_RAW_MAX = 400                         # 「기록 원문」에 그대로 보이는 글자 수(판단 12) — 넘으면 기록 딥링크
CHAIN_RAW_MORE = "… 기록에서 전체 보기"
# 다시 줄 끝의 터미널 명령 괄호(판단 14) — `chain_state` 의 정해진 꼴(RESTART_B1·RESTART_B2·LAUNCH_AGAIN·첫 회차)만 맞는다
CHAIN_CLI_TAIL = re.compile(r"\s*\(((?:issue-launch|issue-close)[^)]*)\)")
CHAIN_DEP_TEXT = re.compile(r"선행 #(\d+) 끝내기")
CHAIN_ASK_TEXT = "결정에 답하기"
CHAIN_ACT_KINDS = ("broken", "idle", "past")       # 카드에 띄우기 자리를 다는 갈래(판단 2) — 예약은 그날 관제소가, 닫을 차례는 닫기다
CHAIN_ACT_PEND = "띄우기 전 확인 중"
CHAIN_ACT_FAIL = "확인하지 못했다 — 머리 줄에서 띄우기"
CHAIN_FAIL_TITLE = "사슬 상태를 읽지 못했다"
CHAIN_FAIL_WHY = "구성원 줄과 아래 접이는 그대로다"
CHAIN_RETRY = "다시 받기"


def chain_retry_path(iid):
    """「다시 받기」 경로(접두는 부르는 쪽이 `ui.base()` 로 붙인다) — 그릴 때마다 다른 `?again=` 를 붙인다.

    사슬 보기 줄은 `/issues/N#lineage` 로 착지시킨다(#1956 D10). 같은 문서에서 조각만 같은 주소로 가면 브라우저는
    다시 받지 않고 스크롤만 한다(fragment navigation) — 그래서 쿼리를 붙이고, 다시 그린 쪽은 또 다른 값을 실어
    두 번째 누름도 새로 받는다(#1964 리뷰)."""
    return f"/issues/{int(iid)}?again={time.time_ns() // 1_000_000}#lineage"
CHAIN_SESS_LINK = "세션 보기·종료"
CHAIN_MORE = "기록과 이어 가는 길"
HANDOFF_NAME = "HANDOFF.md"


def _open_all(state):
    """사슬의 열린 구성원(`state["open"]`)에 일 층의 사슬 밖 열린 것(`state["work"]["open"]`, 읽기 실패 표지면 없다)을 더한 목록."""
    state = state or {}
    return list(state.get("open") or ()) + list((state.get("work") or {}).get("open") or ())


def chain_raw_line(conn, iid, miss, at):
    """「기록 원문」의 원래 줄(판단 12) — 판정이 120자로 자른 `miss`(끝이 `…`)일 때만 그 초(`at`)에 남은 이 이슈 기록 줄을 모두
    받아, 잘린 앞부분으로 시작하는 줄 가운데 id 가 가장 큰 것을 {"id","text"} 로 돌려준다. 잘리지 않았거나 맞는 줄이 없으면 None —
    가리킬 줄을 모르니 링크를 지어내지 않는다. 판정이 줄바꿈을 빈칸으로 바꿔 자르므로 같은 꼴로 견준다(`chain_state._clip`)."""
    if not miss or not miss.endswith("…") or not at:
        return None
    head, best = miss[:-1], None
    for lid, text in conn.execute("SELECT id, text FROM issue_log WHERE issue_id=? AND at=? ORDER BY id", (iid, at)):
        flat = (text or "").replace("\n", " ").strip()
        if flat.startswith(head):
            best = {"id": int(lid), "text": flat}
    return best


def chain_raw_lines(conn, state):
    """열린 구성원마다 `chain_raw_line` — {이슈 번호: {"id","text"}}. 상세가 판정과 같은 연결로 한 번 부른다.
    일 층의 사슬 밖 막는 것·남겨 둔 것(`work["open"]`, 이슈 #20134)도 같은 꼴로 그리므로 함께 본다."""
    out = {}
    for o in _open_all(state):
        got = chain_raw_line(conn, o["id"], o.get("miss"), o.get("at"))
        if got:
            out[o["id"]] = got
    return out


def chain_known_deps(conn, state):
    """열린 선행 기다림 구성원들의 미완 선행 번호 집합 — 판정(`kind_of` 의 dep)과 같은 원천(`tracker.open_blockers_map`).
    다시 줄 「선행 #N 끝내기」의 #N 은 이 집합에 든 번호만 링크다(죽은 링크 그물 `tests/test_issue_link_net.py`)."""
    ids = [o["id"] for o in _open_all(state) if o.get("kind") == "dep"]
    if not ids:
        return set()
    return {int(b) for bs in tracker.open_blockers_map(conn, ids).values() for b in bs}


def chain_mark_asks(conn, state):
    """열린 구성원 가운데 결정 기다림(`ask`)인 팀원 요청에 `ask_card` 표를 단다 — 다시 줄 「결정에 답하기」가 일반 결정 길(`#idec`) 대신
    요청 카드로 간다(이슈 #20494 판 3 정한 것 10). 상세 한 번의 판정 결과에만 단다."""
    opens = [o for o in _open_all(state) if o.get("kind") == "ask"]
    asks = askcopy.ask_ids(conn, [o["id"] for o in opens]) if opens else frozenset()
    for o in opens:
        if o["id"] in asks:
            o["ask_card"] = True


def _handoff_word(iid):
    """「HANDOFF.md」 낱말 — HANDOFF 화면(`/issues/N/handoff`) 링크(판단 19·20)."""
    return f'<a href="{ui.base()}/issues/{int(iid)}/handoff">{HANDOFF_NAME}</a>'


def _restart_html(o, known=None):
    """다시 줄 본문(판단 2·14·19) — (HTML, 터미널 명령 title 글, HANDOFF 낱말을 실었나). 끝의 `(issue-launch N)` 괄호는 걷어
    title 로 옮기고, HANDOFF 머리의 낱말·ask 의 「결정에 답하기」·dep 의 「#N」만 링크다."""
    text = o.get("restart") or ""
    cmds = CHAIN_CLI_TAIL.findall(text)
    text = CHAIN_CLI_TAIL.sub("", text)
    title = " · ".join(cmds)
    head = ""
    with_handoff = text.startswith(chain_state.HANDOFF_READ)
    if with_handoff:
        head = _handoff_word(o["id"]) + ui.esc(chain_state.HANDOFF_READ[len(HANDOFF_NAME):])
        text = text[len(chain_state.HANDOFF_READ):]
    dep = CHAIN_DEP_TEXT.fullmatch(text) if o.get("kind") == "dep" else None
    if o.get("kind") == "ask" and text == CHAIN_ASK_TEXT:
        href = askcard.card_loc(o["id"]) if o.get("ask_card") else f'/issues/{int(o["id"])}#idec'
        body = f'<a href="{ui.esc(ui.addr(href))}">{CHAIN_ASK_TEXT}</a>'
    elif dep and int(dep.group(1)) in (known or ()):            # 실존하는 미완 선행만 링크(`chain_known_deps`)
        n = int(dep.group(1))
        body = f'선행 <a href="{ui.base()}/issues/{n}#lineage">#{n}</a> 끝내기'
    else:
        body = ui.esc(text)
    return head + body, title, with_handoff


def _chain_raw_html(o, raw):
    """「기록 원문」 본문(판단 12·13) — 원래 줄을 찾았으면 400자까지 그대로, 넘으면 기록 딥링크. 못 찾았으면 판정 글 그대로."""
    got = (raw or {}).get(o["id"])
    if not got:
        return ui.link_refs(ui.esc(o["miss"]), o.get("refs") or ())     # 기다린 이슈 번호만 링크(#20094)
    text = got["text"]
    if len(text) <= CHAIN_RAW_MAX:
        return ui.esc(text)
    return (ui.esc(text[:CHAIN_RAW_MAX])
            + f' <a href="{ui.base()}/issues/{int(o["id"])}#log{got["id"]}">{CHAIN_RAW_MORE}</a>')


def _chain_act_slot(iid):
    """띄우기 자리(판단 3) — 첫 그림은 「띄우기 전 확인 중」 한 줄이고 폼이 없다. `web/frag.js` 가 조각 `/issues/N/chainact` 로
    바꿔 끼우고, 못 받으면 `data-fail` 글을 머리 줄(`#launch`) 링크로 그린다. 스크립트가 없을 때도 같은 링크다."""
    fail = f'<a href="#launch">{CHAIN_ACT_FAIL}</a>'
    return (f'<div class="cs-act" data-frag="{ui.esc(ui.addr(f"/issues/{int(iid)}/chainact"))}"'
            f' data-fail="{CHAIN_ACT_FAIL}" data-fail-href="#launch">'
            f'<p class="cs-pend">{CHAIN_ACT_PEND}</p><noscript><p class="cs-pend">{fail}</p></noscript></div>')


def _chain_state_lines(state, *, iid=None, raw=None, err="", act=True, known=None, rel=None):
    """계보 카드의 사슬 상태 블록(spec 5.5, 이슈 #1964) — `chain_state.build` 결과의 열린 구성원마다 한 줄(꼬리 먼저, 중간
    다음 — `state["open"]` 순서 그대로). 판정·갈래·글은 CLI(`chain_cli.format_chain`)와 같고, 그리는 꼴만 카드 몫이다.

    - 열린 구성원이 하나이고 그것이 이 쪽 이슈(`iid`)이면 「꼬리 #N」 이름을 뺀다(판단 16). 그 밖에는 이 쪽은 굵게, 남은
      `/issues/N#lineage` 링크(판단 17).
    - 「기록 원문」은 `raw`(`chain_raw_lines`)에 원래 줄이 있으면 400자까지(판단 12·13). 「다시」는 터미널 괄호를 title 로(14),
      HANDOFF.md 낱말이 링크이고(19), 다시 줄이 HANDOFF 머리로 시작하지 않을 때만 「인계 HANDOFF.md」 줄을 둔다.
    - 이 쪽 이슈는 알약과 까닭 한 줄만 보이고 나머지는 접이 `.cs-more` 안이다(이슈 #20018 판단 39, `web/lineage.js` 가 `#lineage` 로 오면 편다).
    - 이 쪽 이슈가 끊김·띄울 차례·대기면 띄우기 자리(`_chain_act_slot`, 판단 3), 도는 중이면 세션 칸 링크(판단 9).
    - `err`(판정 예외 한 줄)가 있으면 실패 상자와 「다시 받기」(판단 23). 세션 모름 줄 뒤에도 「다시 받기」(판단 24).
    - `rel`({이슈 번호: 글})이 있으면 그 줄 머리 아래 작은 줄로 관계를 적는다 — 일 층의 「막는 것」 묶음이 쓴다(이슈 #20134 판단 17).
    사슬이 다 닫혔거나 `state` 가 없으면 ''. act=False 면 띄우기 자리를 그리지 않는다(조정 이슈)."""
    if err:
        retry = (f'<p class="cs-retry"><a class="btn sm ghost nx-b" href="{ui.base()}{chain_retry_path(iid)}">'
                 f'{CHAIN_RETRY}</a></p>' if iid is not None else "")
        return f'<div class="chain-state">{ui.alert(CHAIN_FAIL_TITLE, err, CHAIN_FAIL_WHY)}{retry}</div>'
    if not state or state.get("done") or not state.get("open"):
        return ""
    if iid is None:
        iid = next((m["id"] for m in state.get("members", ()) if m.get("cur")), None)
    lone = len(state["open"]) == 1 and state["open"][0]["id"] == iid
    out = ""
    for o in state["open"]:
        kind, ic = chain_pill(o)
        mine = o["id"] == iid
        who = ""
        if not lone:
            label = ui.esc(f'{chain_state.ROLE_WORD.get(o["role"], o["role"])} #{o["id"]}'.strip())   # 사슬 밖 줄은 역할이 비어 번호만
            who = (f'<b class="cs-who">{label}</b> ' if mine
                   else f'<a class="cs-who" href="{ui.base()}/issues/{int(o["id"])}#lineage">{label}</a> ')
        when = chain_state.clock_text(o.get("at"))
        out += (f'<div class="cs-line" data-kind="{ui.esc(o["kind"])}"><p class="cs-head">{who}'
                f'{ui.pill(kind, o["word"], ic=ic)} <span class="cs-why">{ui.link_refs(ui.esc(o["why"]), o.get("refs") or ())}</span>'
                + (f' <span class="cs-when">({ui.esc(when)})</span>' if when else "") + '</p>'
                + (f'<p class="cs-sub cs-rel">{ui.esc(rel[o["id"]])}</p>' if (rel or {}).get(o["id"]) else ""))
        more = ""
        if o.get("miss"):                                    # 갈래와 무관 — CLI(`format_chain`)와 같은 조건
            more += f'<p class="cs-sub"><span class="cs-k">기록 원문</span> {_chain_raw_html(o, raw)}</p>'
        with_handoff = False
        if o.get("restart"):
            body, title, with_handoff = _restart_html(o, known)
            tip = f' title="{ui.esc("터미널: " + title)}"' if title else ""
            more += f'<p class="cs-sub"{tip}><span class="cs-k">다시</span> {body}</p>'
        if o.get("handoff") and not with_handoff:
            more += f'<p class="cs-sub"><span class="cs-k">인계</span> {_handoff_word(o["id"])}</p>'
        elif o.get("handoff_unknown"):
            more += f'<p class="cs-sub"><span class="cs-k">인계</span> {_handoff_word(o["id"])} 모름 — {ui.esc(o["handoff_unknown"])}</p>'
        if mine and o["kind"] == "run":
            more += f'<p class="cs-sub"><a href="#sessions">{CHAIN_SESS_LINK}</a></p>'
        elif mine and act and o["kind"] in CHAIN_ACT_KINDS and not state.get("live_unknown"):
            more += _chain_act_slot(o["id"])
        if mine and more:                                    # 머리 줄 진단이 같은 말을 한다(이슈 #20018 판단 39)
            more = (f'<details class="cs-more" data-fresh-ok><summary>{ui.icon("expand_more")} {CHAIN_MORE}</summary>{more}</details>')
        out += more + "</div>"
    if state.get("live_unknown"):
        retry = f' · <a href="{ui.base()}{chain_retry_path(iid)}">{CHAIN_RETRY}</a>' if iid is not None else ""
        out += f'<p class="cs-sub cs-unknown">{ui.esc(chain_state.UNKNOWN_LINE)}{retry}</p>'
    return f'<div class="chain-state">{out}</div>'


HANDOFF_SECRET = "HANDOFF.md 를 열지 않았다 — 비밀 자리로 보인다"
HANDOFF_BIG = "HANDOFF.md 가 커서 그리지 않는다"
HANDOFF_NOT_TEXT = "HANDOFF.md 가 글 파일이 아니라 그리지 않는다"
HANDOFF_MISSING = "HANDOFF.md 가 없다"
HANDOFF_UNKNOWN = "HANDOFF.md 가 있는지 모른다"
HANDOFF_OLD = "마지막으로 읽은 HANDOFF.md 다"
HANDOFF_WAIT_SEC = 3.0          # 다른 PC 의 인계문을 처음 읽을 때 기다리는 시간(이슈 #20676)


def _handoff_secret(path):
    """경로와 그 위 조각마다 비밀 그물(`fileview.is_secret`)을 잰다 — 하나라도 걸리면 True(판단 20)."""
    import fileview
    paths, names = fileview._secret_paths(), fileview.secret_names()
    for p in {path, os.path.realpath(path)}:
        cur = p
        while cur and cur != os.path.dirname(cur):
            if fileview.is_secret(cur, None, paths=paths, names=names):
                return True
            cur = os.path.dirname(cur)
    return False


BOX_HANDOFFS_SHOWN = 5                      # 상자의 인계문을 한 화면에 싣는 수(이슈 #20643)


def render_handoff(iid):
    """`GET /issues/<N>/handoff` — 그 이슈 워크트리의 HANDOFF.md 를 md 로 그리는 읽기 전용 화면(이슈 #1964 판단 20).

    경로는 `chain_state.find_handoff(N)` 값뿐이다 — 요청에서 경로를 받지 않는다. 머리 「HANDOFF.md — #N 제목」, 메타 줄
    「#N 계보로 돌아가기」 · 고친 때 · 바이트, 그 아래 절대 경로 한 줄, 본문은 이슈 본문과 같은 `md_html`. 응답 꼴:
    비밀 그물에 걸리면 403 + 상자, `fileview.TEXT_MAX_BYTES` 를 넘거나 UTF-8 이 아니면 200 + 상자, 파일·이슈가 없으면 404.
    다른 PC 의 워크트리에 있으면(이슈 #20676) 그 PC 에서 읽은 글을 그리고, 못 읽어 있는지 모르면 200 + 상자다.
    붙은 API 세션이 상자에서 저장한 인계문(`chain_state.box_handoffs`, 이슈 #20643)은 그 아래에 새것부터 `BOX_HANDOFFS_SHOWN` 개까지 잇고
    나머지는 수로 말한다. 파일이 없어도 있으면 200 이다. 상자가 지은 글이라 md 로 그리지 않고 글자 그대로, 앞부분만 보인다.
    (code, html)."""
    import fileview

    def page(body, title="HANDOFF.md"):
        return ui.page(title, body, active="/issues")

    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
        boxed = tracker.box_bgs(conn, iid)
    finally:
        conn.close()
    if row is None:
        return 404, page(ui.empty("없는 이슈다"))
    link = f'<a href="{ui.base()}/issues/{int(iid)}#lineage">#{int(iid)} 계보로 돌아가기</a>'
    back = f'<p class="meta">{link}</p>'
    title = f'HANDOFF.md — #{int(iid)} {row["title"]}'

    def card(when, size, where, body):
        at = f" · {ui.esc(ui.fmt_dt(when))}" if when else ""
        return (f'<div class="card hf"><div class="card-head"><span class="card-title">{ui.esc(title)}</span></div>'
                f'<p class="meta">{link}{at} · {size:,}바이트</p>'
                f'<p class="meta hf-path">{ui.esc(where)}</p>{body}</div>')

    def raw(text, size):
        cut = (f'<p class="meta">앞 {len(text.encode()):,}바이트만 보인다. 나머지는 위 ref 의 HANDOFF.md 에 있다.</p>'
               if size > len(text.encode()) else "")
        return f'{cut}<div class="md"><pre style="white-space:pre-wrap;overflow-wrap:anywhere">{ui.esc(text)}</pre></div>'

    shown, rest = chain_state.box_handoffs(boxed, BOX_HANDOFFS_SHOWN)
    boxes = "".join(card(at, size, f"refs/handoff/api/{bg}/{branch}", raw(text, size)) for bg, branch, at, text, size in shown)
    if rest:
        boxes += f'<p class="meta">상자에서 저장한 더 오래된 인계문 {rest}개는 싣지 않았다. refs/handoff/api/ 아래에 있다.</p>'
    path = chain_state.find_handoff(iid)
    if not path.startswith("/"):
        path, text, why = chain_state.far_handoff(iid, wait=HANDOFF_WAIT_SEC)
        if path and _handoff_secret(path.partition(":")[2]):
            return 403, page(ui.alert(HANDOFF_SECRET, path) + back + boxes)
        if path:
            with textlinks.by(path.partition(":")[0]):
                body = md_html(text)
            return 200, page(card("", len(text.encode()), path, (ui.alert(HANDOFF_OLD, why) if why else "") + body) + boxes, title=title)
        if why:
            return 200, page(ui.alert(HANDOFF_UNKNOWN, why) + back + boxes)
    if not path:
        if boxes:
            return 200, page(boxes, title=title)
        return 404, page(ui.alert(HANDOFF_MISSING, f"#{int(iid)} 워크트리에서 HANDOFF.md 를 찾지 못했다") + back)
    if _handoff_secret(path):
        return 403, page(ui.alert(HANDOFF_SECRET, path) + back + boxes)
    got = fileview.open_regular(os.path.realpath(path))
    if got is None:
        return 404, page(ui.alert(HANDOFF_MISSING, path) + back + boxes)
    f, st = got
    with f:
        if st.st_size > fileview.TEXT_MAX_BYTES:
            return 200, page(ui.alert(HANDOFF_BIG, f"{st.st_size:,}바이트 · {path}") + back + boxes)
        data = f.read(fileview.TEXT_MAX_BYTES + 1)
    text = fileview._text(data, len(data))
    if text is None:
        return 200, page(ui.alert(HANDOFF_NOT_TEXT, f"{st.st_size:,}바이트 · {path}") + back + boxes)
    when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime))
    return 200, page(card(when, st.st_size, path, md_html(text)) + boxes, title=title)


def _chain_member_pill(state, r):
    """구성원 줄 알약(판단 18) — 열린 구성원은 사슬 갈래 알약(상태 줄과 같은 표), 닫힌 구성원과 `state` 가 없을 때는 종전 상태 알약."""
    o = next((x for x in (state or {}).get("open") or () if x["id"] == r["id"]), None)
    if o is None or r["state"] == "done":
        return _pill_for(r)
    kind, ic = chain_pill(o)
    return ui.pill(kind, o["word"], ic=ic)


TURN_PILL_KINDS = ("broken", "past", "close", "resv", "wait")       # 머리 알약·칩이 저장된 상태 대신 부르는 갈래(이슈 #20018)


def _turn_of(state, row):
    """이 이슈가 목록에서 예약·지난 예약·닫을 차례·끊김·띄울 차례(회차가 보통으로 끝남)로 불리면 그 사슬 판정(`chain_state.build` 의 열린 구성원), 아니면 None."""
    o = next((x for x in (state or {}).get("open") or () if x["id"] == row["id"]), None)
    if o is None or row["state"] == "done":
        return None
    return o if o["kind"] in TURN_PILL_KINDS or chain_state.round_ended(o) else None


def _pending_word(state, row):
    """닫혔는데 일이 안 끝난 처음 이슈면 「닫힘 · 일 아직」, 아니면 None — 설정 카드 상태가 따른다(이슈 #20134 판단 26·44). 저장된 상태는
    바꾸지 않는다."""
    work = _work_of(state)
    word = workspan.pill_word(work, row["id"]) if work else None
    return word if word and row["state"] == "done" else None


def _head_pill(state, row):
    """상세 머리의 상태 알약 — 목록과 같은 낱말(「예약 12-13」·「띄울 차례」·「닫을 차례」), 그 밖은 저장된 상태.
    닫힌 이슈는 「닫힘」만 말한다 — 어떻게 끝났고 무엇이 남았나는 「지금 할 일」 줄이 말한다(이슈 #20621 결정 4)."""
    if row["state"] == "done":
        return ui.pill("idle", "닫힘")
    o = _turn_of(state, row)
    if o is None:
        return _pill_for(row)
    kind, ic = chain_pill(o)
    return ui.pill(kind, o["word"], ic="" if ic == "warning" else ic)      # 상세 안 경고 아이콘은 계보 카드 하나다(#1964 판단 30)


def _chain_role_pills(state, rid):
    """행 이름 옆 역할 표지 — 시작(`state["root"]` 의 id 와 같다, role 이 아니다)·꼬리·판 밖. `state` 가 없으면 ''."""
    if not state:
        return ""
    m = next((x for x in state.get("members", ()) if x["id"] == rid), None)
    if m is None:
        return ""
    words = []
    if state["root"]["id"] == rid:
        words.append("시작")
    if m.get("role") == "tail":
        words.append("꼬리")
    if m.get("outside"):
        words.append("판 밖")
    return "".join(" " + ui.pill("idle", w) for w in words)


# 일 층(이슈 #20134 판 C, 시안 `specs/2026-12-10-work-span-mockups/decisions.md` 판단 11~21·30~32·44·47) — 계보 카드 맨 위가 처음 이슈·
# 일 시작·일 끝을 말하고, 「막는 것」·「남겨 둔 것」 묶음과 일 전체 나무가 이어진다. 이슈가 하나뿐인 일에는 서지 않는다(판단 21).
# 글은 `workspan` 의 순수 함수가 정하고(판단 27) 여기는 그리는 꼴만 든다. 사슬 낱말(꼬리·중간)은 부모 칸 줄에만 쓰고 일 층은
# 「처음 이슈」·「막는 것」·「남겨 둔 것」을 쓴다(판단 11).
WORK_FAIL_TITLE = "이 일의 다른 이슈를 읽지 못했다"
WORK_FAIL_WHY = "아래 사슬 줄은 그대로다. 다시 받으면 이 쪽을 새로 읽는다."
WORK_LEFT_NOTE = "띄우기 전에는 이 일의 끝을 막지 않는다. 줄을 누르면 그 이슈의 띄우기 자리로 간다."
WORK_LEFT_WORD = "남겨 둠"


def _work_of(state):
    """`state["work"]` 가 이슈 둘 이상인 일이면 그 dict, 아니면 None — 하나뿐인 일·읽기 실패({"error"})·`work` 를 안 켠 호출."""
    w = (state or {}).get("work")
    return w if w and "error" not in w and w.get("size", 0) >= 2 else None


def _work_span(work, iid, *, skip_first=False):
    """행 시트·오른쪽 판의 일 줄(판단 14) — 처음 이슈·일 시작·일 끝. 처음 이슈 칸은 줄 전체가 링크 하나다(판단 30).
    skip_first: 처음 이슈 줄을 빼고 두 줄만 — 그 값은 위 값 표(`flow_view.value_table`)에 있다(이슈 #20284 S4). 처음 이슈
    행이면 표의 「닫힌 때」가 든 처음 이슈 닫힌 때 작은 줄을, 표에 「막는 것」 줄이 서면(`row_parts` 의 wait) 「 · 막는 것 n건」도 뺀다 — 구성원
    행은 표가 그 값을 싣지 않아 그대로 둔다."""
    first = workspan.brief_first(work)             # `work_of` 값이든 목록 요약(`workspan.index`, 행 시트)이든
    own = skip_first and first == iid
    lines = workspan.span_lines(work, drop_closed=own, drop_block=own and workspan.row_parts(work, iid)["wait"])
    head = ""
    if not skip_first:
        who = ("이 이슈" if first == iid else
               f'<a class="first" href="{ui.base()}/issues/{int(first)}"><span class="num">#{int(first)}</span> {ui.esc(workspan.first_title(work))}</a>')
        head = f'<dt>처음 이슈</dt><dd>{who}</dd>'
    strong, rest = lines["end"]
    subs = "".join(f'<span class="wk-s">{ui.esc(t)}</span>' for t in lines["subs"])
    return (f'<dl class="wk-span">{head}<dt>일 시작</dt><dd>{ui.esc(lines["start"])}</dd>'
            f'<dt>일 끝</dt><dd><b class="wk-end">{ui.esc(strong)}</b>{ui.esc(rest)}{subs}</dd></dl>')


def _work_rel(work):
    """{이슈 번호: 관계 글} — 「처음 이슈」·「#N 후속」(부모 칸)·「#N 에서」(이어 생김). 막는 것 줄 아래 작은 줄이다(판단 17)."""
    out = {}
    for m in work["members"]:
        out[m["id"]] = ("처음 이슈" if m["link"] == "root" else f'#{m["up"]} 후속' if m["link"] == "parent" else f'#{m["up"]} 에서')
    return out


def _work_blockers(state, work):
    """막는 것의 `open` 원소 — 처음 이슈 → 부모 칸 구성원(지금 꼬리·중간 차례) → 이어 생긴 것(나무 차례, 판단 17)."""
    chain_open = list((state or {}).get("open") or ())
    by = {o["id"]: o for o in work.get("open") or ()}
    by.update({o["id"]: o for o in chain_open})
    rank = {o["id"]: n for n, o in enumerate(chain_open)}
    pos = {m["id"]: n for n, m in enumerate(work["members"])}
    link = {m["id"]: m["link"] for m in work["members"]}
    first = work["first"]["id"]
    ids = [i for i in work["blocking"] if i in by]
    ids.sort(key=lambda i: (0 if i == first else 1 if link[i] == "parent" else 2, rank.get(i, len(rank)), pos[i]))
    return [by[i] for i in ids]


def _work_sec(title, n, body, note=""):
    """묶음 한 칸 — 머리 「막는 것 1」, 아래 안내(있으면)와 줄들."""
    return (f'<section class="wk-sec"><div class="wk-h">{ui.esc(title)} <span class="cnt">{int(n)}</span></div>'
            + (f'<p class="wk-note">{ui.esc(note)}</p>' if note else "") + body + '</section>')


def _work_member_pill(state, work, m):
    """나무·묶음 줄 오른쪽 알약 — 닫혔는데 일이 안 끝난 처음 이슈는 「닫힘 · 일 아직」(판단 44), 안 띄운 열린 것은 「남겨 둠」,
    사슬의 열린 구성원은 갈래 알약(`_chain_member_pill` 과 같은 표), 나머지는 저장된 상태."""
    word = workspan.pill_word(work, m["id"])
    if word and m["state"] == "done":
        return ui.pill("idle", word)
    if m["state"] == "done":
        return _pill_for(m)
    if m["id"] in work["left"]:
        return ui.pill("idle", WORK_LEFT_WORD)
    o = next((x for x in _open_all(state) if x["id"] == m["id"]), None)
    if o is None:
        return _pill_for(m)
    kind, ic = chain_pill(o)
    return ui.pill(kind, o["word"], ic=ic)


def _work_left(work, iid, left_at):
    """「남겨 둔 것」 묶음(판단 19) — 열린 것만. 줄을 누르면 그 이슈의 띄우기 자리(`#launch`)로 가고 줄 안 단추는 없다."""
    by = {m["id"]: m for m in work["members"]}
    rel = _work_rel(work)
    items = ""
    for i in work["left"]:
        m = by[i]
        made = (left_at or {}).get(i) or ""
        sub = " · ".join(x for x in (rel[i], f"{made[5:10]} 등록" if made else "") if x)
        inner = (f'<div class="row-main"><div class="row-name"><span class="m-id">#{i}</span> {ui.esc(m["title"])}</div>'
                 f'<div class="wk-sub">{ui.esc(sub)}</div></div>{ui.pill("idle", WORK_LEFT_WORD)}')
        items += (f'<div class="row cur" aria-current="true">{inner}</div>' if i == iid else
                  f'<a class="row" href="{ui.base()}/issues/{int(i)}#launch" title="#{int(i)} 머리 줄의 띄우기 자리로">{inner}</a>')
    return _work_sec("남겨 둔 것", len(work["left"]), f'<div class="rows">{items}</div>', note=WORK_LEFT_NOTE)


def _work_tree(state, work, iid):
    """전체 나무(판단 20) — 처음 이슈 줄은 「시작」, 이어 생긴 이슈는 「생김」(판단 12). 누르는 자리는 줄 전체 하나(판단 30)이고 지금 이슈 줄은
    링크가 아니다. 접는 것은 이 나무가 든 「이 일 전체」 접이 몫이다(`issue_rel.whole`)."""
    items = ""
    for m in work["members"]:
        cur = m["id"] == iid
        name = f'<span class="m-id">#{m["id"]}</span> {ui.esc(m["title"])}'
        mark = f'{ui.icon("arrow_right_alt")} ' if cur else ""
        roles = (" " + ui.pill("idle", "시작") if m["link"] == "root" else "") + (" " + ui.pill("idle", "생김") if m["link"] == "from" else "")
        d = m["depth"]
        dcls = f" d{min(d, 4)}" if d else ""
        inner = (f'<div class="row-main"><div class="row-name">{mark}{name}{roles}</div></div>'
                 f'{_work_member_pill(state, work, m)}')
        items += (f'<div class="row{dcls} cur" aria-current="true">{inner}</div>' if cur else
                  f'<a class="row{dcls}" href="{ui.base()}/issues/{int(m["id"])}">{inner}</a>')
    return _work_sec("전체", len(work["members"]), f'<div class="rows">{items}</div>')


def _chain_rows(state, chain, iid):
    """사슬 구성원 줄 — 일 층(`_work_tree`)이 없을 때(일 읽기 실패) 「이 일 전체」에 선다. 한 건뿐이면 빈 글."""
    items = ""
    for r in chain:
        cur = r["id"] == iid
        name = f'#{r["id"]} {ui.esc(r["title"])}'
        if not cur:
            name = f'<a href="{ui.base()}/issues/{r["id"]}">{name}</a>'
        mark = f'{ui.icon("arrow_right_alt")} ' if cur else ""
        d = r.get("_depth") or 0
        dcls = f" d{min(d, 4)}" if d else ""
        items += (f'<div class="row{dcls}"><div class="row-main">'
                  f'<div class="row-name">{mark}{name}{_chain_role_pills(state, r["id"])}</div></div>'
                  f'{_chain_member_pill(state, r)}</div>')
    return f'<div class="rows">{items}</div>' if len(chain) > 1 else ""


def _left_made(conn, state):
    """{남겨 둔 것 번호: 만든 때} — 일 층의 「남겨 둔 것」 줄에 「MM-DD 등록」을 단다. 일 층이 없으면 빈 dict."""
    work = _work_of(state)
    ids = list(work["left"]) if work else []
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r[0]: r[1] for r in conn.execute(f"SELECT id, created FROM issue_task WHERE id IN ({marks})", ids)}


def _work_fail_box(err, iid):
    """읽기 실패 상자(판단 31) — 사람 말 한 줄과 「다시 받기」, 예외 글은 「자세히」 안. 아래 사슬 줄은 그대로 선다."""
    return ('<div class="wk-fail" role="alert">'
            + ui.alert(WORK_FAIL_TITLE, "", WORK_FAIL_WHY)
            + f'<p class="cs-retry"><a class="btn sm ghost nx-b" href="{ui.base()}{chain_retry_path(iid)}">{CHAIN_RETRY}</a></p>'
            f'<details class="wk-why"><summary>자세히</summary><p>{ui.esc(err)}</p></details></div>')


def _work_layer(state, work, row, *, raw, known, act, left_at):
    """일 층 본체(판단 17~20) — 「막는 것」(줄은 지금 사슬 상태 블록과 같은 `_chain_state_lines` 가 그린다), 「남겨 둔 것」, 그 둘에 안 든 사슬
    열린 구성원(드물다 — 종전 블록 그대로), 전체 나무. 일의 시작은 ⋯ 정보 줄이, 끝과 다시 열린 까닭은 진단의 「일」 줄이 적는다(이슈 #20621)."""
    iid = row["id"]
    out = ""
    blockers = _work_blockers(state, work)
    if blockers:
        sub = {"open": blockers, "members": state.get("members", ()), "live_unknown": state.get("live_unknown", False), "done": False}
        out += _work_sec("막는 것", len(blockers),
                         _chain_state_lines(sub, iid=iid, raw=raw, act=act, known=known, rel=_work_rel(work)))
    if work["left"]:
        out += _work_left(work, iid, left_at)
    listed = set(work["blocking"]) | set(work["left"])
    rest = [o for o in state.get("open") or () if o["id"] not in listed]
    if rest:
        out += _chain_state_lines(dict(state, open=rest, live_unknown=False), iid=iid, raw=raw, act=act, known=known)
    return out + _work_tree(state, work, iid)


_DROP_HINT = "담당 제안 drop"            # 분류기가 남기는 `[분류 제안]` 줄의 낱말(`issue_triage.apply`)


def _drop_why(entries):
    """「안 함」 제안의 까닭 — 마지막 `[분류 제안]` 줄에서 담당 제안 뒤 「 — 」 다음 글. 없으면 빈 글."""
    for e in reversed(sorted(entries, key=lambda x: x["id"])):
        text = e["text"] or ""
        if text.startswith("[분류 제안]") and _DROP_HINT in text:
            return text.split(_DROP_HINT, 1)[1].partition(" — ")[2].strip()
    return ""


def _propose_card(token, row, back, *, why="", kept=False):
    """분류 제안 카드(이슈 #200) — `owner_hint` 만 있고 `owner` 는 아직
    미정일 때만 렌더(그 외는 빈 문자열). 확정되면(owner 값이 서면) 다시
    안 보인다 — set_owner_hint 거절 규칙(owner!='' 은 재제안 금지)과 같은
    '확정 후엔 제안이 안 산다' 계약을 화면에서도 지킨다.

    버튼 두 개는 각각 독립 <form>이다 — handle_owner 는 폼당 owner 값 하나만
    받는다(핸들러가 그 값으로 tracker.update 를 부르면 owner_hint 도 함께
    지워진다, tracker.update 계약).

    `why` 는 「안 함」 제안의 까닭(`_drop_why`), `kept` 는 이슈 조정자가 맡는 이슈(조정 이슈와 그 하위)다 — 닫기를 두지 않는다."""
    iid = row["id"]
    hint = row.get("owner_hint") or ""
    if not (hint and not row.get("owner")):
        return ""
    claude = driver.uses_claude()
    title = "Claude 제안" if claude else "제안"
    if hint == "drop":
        # 「안 함」 제안엔 **담당을 정하는 단추를 안 낸다**(이슈 #710) — 이 카드의 두 단추는 `owner` 를 claude/me 로 확정하는 것뿐이라,
        # "안 해도 된다" 는 제안이 「클로드에게 위임」으로 둔갑한다. 서는 것은 「안 하고 닫기」 하나다(이슈 #20619 — 상태별 판정 칸이 하던 일):
        # 까닭을 받아 「절단」으로 닫고, 답 안 한 결정을 함께 거둔다(`withdraw`, `handle_state`). 진행 중인 이슈는 세션이 일하고 있을 수
        # 있어 안 선다(판정 칸과 같은 규칙).
        act = ""
        if row.get("state") in ("open", "hold") and not kept:
            import next_view     # 함수 안 — next_view 가 이 모듈을 싣는다(순환)
            act = '<div class="btns end">' + next_view.close_box(
                iid, token, was=row["state"], tip="이 이슈를 하지 않고 닫는다 — 절단으로 닫고 답 안 한 결정도 함께 거둔다",
                note="안 적어도 된다. 이슈 기록에 남는다", cls="pr-close", btn="btn sm", fid="pr-why", fields=(("withdraw", "1"),)) + "</div>"
        return (
            '<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("send")} {title}</span>'
            '</div>'
            f'<p class="meta"><strong>안 함</strong> — {ui.esc(why or "이유는 기록의 [분류 제안] 줄에 있다")}</p>{act}</div>')
    return (
        '<div class="card"><div class="card-head">'
        f'<span class="card-title">{ui.icon("send")} {title}</span></div>'
        # 갈래마다 문구가 다르다 — `HINT_LABEL` 을 그대로 끼우면 me 제안이
        # "내가에게 위임" 이 된다. (종전 문구는 hint 와 무관하게 늘
        # "클로드에게 위임" 이라 me 제안에서 틀린 말을 하고 있었다.)
        # API 모델만 켠 관제소에는 Claude 가 없어 「세션에 맡기기」 로 말한다.
        f'<p class="meta">{title}: '
        f'{(("클로드에게 위임" if claude else "세션에 맡기기") if hint == "claude" else "직접 처리")}'
        ' — 이유는 결정 로그의 [위임 제안] 항목</p>'
        '<div class="btns end">'
        f'<form action="{ui.base()}/issues/{iid}/owner" method="post" '
        'style="display:inline">'
        + ui.hidden("token", token) + ui.hidden("back", back)
        + ui.hidden("owner", "claude")
        + '<button type="submit" class="btn sm"'
        + ui.tip("처리 주체를 클로드로 확정한다 — 위임 대기 큐에 들어간다" if claude
                 else "처리 주체를 세션으로 확정한다 — 위임 대기 큐에 들어간다")
        + '>위임 확정</button></form>'
        f'<form action="{ui.base()}/issues/{iid}/owner" method="post" '
        'style="display:inline">'
        + ui.hidden("token", token) + ui.hidden("back", back)
        + ui.hidden("owner", "me")
        + '<button type="submit" class="btn sm ghost"'
        + ui.tip("처리 주체를 직접(나)으로 확정한다")
        + '>직접 처리</button></form>'
        '</div></div>')


def decision_card(token, iid, back, *, keep=(), data_key="", anchor=True):
    """이슈 상세의 결정 카드(이슈 #404 Task 8). 열린 결정이 없으면 빈
    문자열 — 카드가 늘 자리를 차지하면 결정 없는 이슈에서 로그 카드가
    아래로 밀린다(다른 카드들과 같은 '0건이면 안 그린다' 관용, `issue_rel.merged`
    ·`_propose_card` 참조).

    로그 카드 **위**에 놓인다(호출부 주석 참조) — 결정은 답을 기다리는
    것이고 로그는 읽는 것이라, 답할 것이 먼저 보여야 한다.

    행 렌더는 `decisions._decision_row` 를 그대로 재사용한다 — `/decisions`
    대기함과 옵션 버튼·기본값 버튼·자유 답변 칸이 같은 모양이어야, 어느
    화면에서 답하든 같은 조작을 배운다. back 은 지금 안 쓴다(카드 안 폼은
    각자 이 상세로 돌아온다, `decisions.py` 의 답 처리 계약) — 인터페이스를
    호출부(목록·홈과 같은 back 인자 관용)와 맞춰 두면 나중에 이 카드에서
    벗어나는 폼이 생겨도 시그니처를 안 바꿔도 된다.

    keep·data_key(이슈 #1082): 작업 흐름 상세 패널이 부른다 — 답 폼에 `back=flow` 를 싣고 결정 행에 목록 행의
    포커스 열쇠를 단다(`decisions._decision_row`). anchor=False 면 `id="idec"` 를 안 단다(패널이 사슬 구성원마다
    카드를 여럿 그릴 때 id 가 겹치지 않게)."""
    import decisions as dmod
    conn = tracker.connect()
    try:
        rows = tracker.decisions(conn, iid, state="open")
        issue = tracker.get(conn, iid) if rows else None
        # 결정과 함께 남긴 글(이슈 #1498 §5.3) — 카드 하나에 한 번 읽는다.
        ctx = dmod.context_lines(conn, rows) if rows else {}
        ask_issue = bool(rows) and tracker.is_ask(conn, iid)
    finally:
        conn.close()
    if not rows:
        return ""
    if ask_issue:
        # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6) — 일반 결정 답 폼을 그리면 서버가 409 로 막는 답을 받는다
        idec = ' id="idec"' if anchor else ""
        return f'<div class="card"{idec}>{askcard.link_line(iid)}</div>'
    # 상세에서 답하면 그 상세로 돌아온다(이슈 #1219) — 빈 keep 이면 `/decisions?d=` 로 튀었다.
    keep = keep or (("back", "issue"), ("iback", back))
    # 결정 재개 표식 토글(이슈 #580) — `/decisions` 카드 머리와 한 벌이다.
    on = issue is not None and tracker.WAIT_DECISION_TAG in (
        issue["tags"] or "").split(",")
    # `id="idec"` — 작업 흐름 행의 「답하기」가 이리로 온다(이슈 #1082, 좁은 화면과 상세 패널 전).
    # 카드 꼴(제안 목록 → 「제안대로 n건 보내기」 → 직접 답할 결정)은 `decisions.decision_area`(이슈 #1326).
    # 패널(keep 에 back=flow)에서 누른 토글은 흐름으로 돌아온다 — 상세로 튀지 않게(`flow.back_loc`)
    flow = dict(keep).get("back") == "flow"
    return dmod.decision_area(token, iid, rows, on=on, keep=keep, data_key=data_key, anchor=anchor,
                              toggle_back="flow" if flow else "detail", ctx=ctx, title="결정 대기" if flow else "답할 결정")


def _team_side(conn, row):
    """이슈 상세의 팀 재료(이슈 #2294 판 C 3.9) — 합류하지 않았으면 None. {"mark": 글, "kind": 알약 갈래,
    "people": 팀 이슈면 담당으로 고를 수 있는 켜진 팀 사람 아이디 목록, 개인 이슈면 None}. 머리 표지는 「팀으로 올리기」
    머리 줄·카드(`_team_up_html`)와 겹치지 않는다 — 그쪽은 올라갈 차례·올리기만 말하고, 이쪽은 번호가 팀인지와 담당이다."""
    mark, kind = tracker.team_mark(conn, row["id"], row.get("assignee"))
    if not mark:
        return None
    people = None
    if teamrange.is_team_id(conn, "issue", row["id"]):
        people = [r[0] for r in conn.execute("SELECT login FROM team_person WHERE disabled=0 ORDER BY login")]
    return {"mark": mark, "kind": kind, "people": people}


def _tail_value(key, inner, label, panel=""):
    """꼬리 줄의 값 하나 — 판(`panel`)이 있으면 누르는 단추와 그 판의 `template`, 없으면(판을 못 그렸다) 같은 글의 글자다."""
    if not panel:
        return f'<span class="iv" data-v="{key}"><span class="ivb">{inner}</span></span>'
    tip = ui.tip(label) if key in ("assignee", "repo", "proj") else ""          # 말줄임이 되는 이름은 올리면 다 보인다
    return (f'<span class="iv" data-v="{key}"><button type="button" class="ivb" data-v-open="{key}" aria-haspopup="dialog"'
            f' aria-expanded="false" aria-label="{ui.esc(label)} — 누르면 고른다"{tip}>{inner}</button>'
            f'<template data-vp="{key}">{panel}</template></span>')


def _tail_row(row, *, word_html, rounds, records, team=None, last="", linked=(), repo=None, projs=(), panels=None, cu=""):
    """상세 머리의 꼬리 줄(이슈 #2309 판단 2·16, #20621 결정 21~33) — 바꿀 수 있는 값(상태·크기·우선순위·담당·팀 담당·저장소·프로젝트)은
    그 자리에서 고르는 단추이고, 사실(마지막 기록 때·회차·기록 수·개인/팀·유지보수)은 작은 글이며, 설정(`#iset`)은 끝의 「설정」이 연다.
    안 정한 값도 「크기 미지정」·「미정」처럼 글로 적어 누를 자리를 남긴다. 닫힌 이슈는 때를 적지 않는다 — 닫은 때는 바로 아래 「지금 할 일」
    줄이 말한다. 고른 뒤 쪽을 다시 열지 않고 이 줄만 다시 그린다(`data-rk-part`) — 판의 `template` 도 안에 두어 함께 바뀐다.

    word_html: 상태 알약(`_head_pill`) — 저장된 상태와 다른 낱말(「띄울 차례」)이면 낭독 이름이 저장된 상태도 말한다. rounds·records:
    회차 수와 기록 수. last: 이슈 로그의 가장 늦은 시각(없으면 고친 때). team: `_team_side` — 팀 이슈면 팀 담당 값이 더 서고(폰에서는
    사실의 글), 합류한 콘솔이면 「개인」·「팀」을 단다. linked·projs: 이 이슈의 프로젝트와 설치의 프로젝트(하나도 없으면 값이 없다).
    repo: `repo_facts` 의 상태(못 쟀으면 저장소 값이 없다). panels: `issue_vals.panels` — 없는 값은 글자만 선다. cu: 「고객 가온물산」 자리(`customer_doors.head`)."""
    import issue_vals     # 함수 안 — issue_vals 가 next_view 를 싣고 next_view 가 이 모듈을 싣는다(순환)
    panels, names = panels or {}, issue_vals.NAMES
    on_team = bool(team) and team["people"] is not None

    def value(key, unset=False, prefix=False, icon=""):
        word = issue_vals.word(row, key, linked=linked, team=team, repo=repo)
        inner = ((f'<span class="ivk">{names[key]}</span> ' if prefix else "") + (ui.icon(icon) + " " if icon else "")
                 + f'<span class="ivx{" no" if unset else ""}">{ui.esc(word)}</span>')
        label = word if word.startswith(names[key]) else f"{names[key]} {word}"
        return _tail_value(key, inner, label, panels.get(key, ""))

    head = _txt_of(word_html)
    stored = issue_vals.word(row, "state")
    pill = word_html if "state" not in panels else word_html[:-len("</span>")] + ui.icon("expand_more") + "</span>"
    values = [_tail_value("state", pill, f"상태 {head}" + ("" if head == stored else f", 저장된 상태 {stored}"), panels.get("state", "")),
              value("size", unset=not row.get("size")), value("prio"),
              value("owner", unset=not row["owner"], prefix=True)]
    if on_team:
        values.append(value("assignee", unset=not row.get("assignee"), prefix=True))
    if repo is not None:
        values.append(value("repo", unset=not (repo["repo"] or repo["key"]), prefix=True, icon="folder_open"))
    if projs:
        values.append(value("proj", unset=not linked, prefix=True))
    when = "" if row["state"] == "done" else f'마지막 기록 {ui.esc(ui.fmt_dt(last or row["updated"]))}'
    side = (f'<span data-teammark="{ui.esc(team["mark"])}">{"팀" if on_team else "개인"}</span>') if team else ""
    facts = " · ".join(x for x in (when, f"회차 {int(rounds)}", f"기록 {int(records)}", side,
                                   "유지보수" if row.get("maint") else "") if x)
    if on_team:        # 폰은 팀 담당 단추가 숨는다 — 사실 줄에 글로 선다
        facts = f'<span class="tph">팀 담당 {ui.esc(issue_vals.word(row, "assignee", team=team))} · </span>' + facts
    return ('<div class="id-tail" id="ival" tabindex="-1" role="group" aria-label="이슈 값" data-rk-part="tail">'
            f'<span class="vals">{"".join(values)}</span>' + cu + f'<span class="facts">{facts}</span>'
            '<a class="id-set" href="#iset" data-sheet data-pact="id-set" aria-label="설정 고치기 — 상태 · 크기 · 우선순위 · 담당">'
            f'{ui.icon("tune")} 설정</a>'
            + "".join(f'<template data-vp="{k}">{panels[k]}</template>' for k in ("kind", "tags", "dates") if k in panels) + '</div>')


def _txt_of(markup):
    """알약 마크업의 보이는 낱말 — 아이콘 이름은 뺀다."""
    return _unescape(re.sub(r'<span class="msr[^>]*>[^<]*</span>|<[^>]+>', "", markup)).strip()


def _value_panels(token, row, *, team, projs, linked, repo, judged, rows):
    """꼬리 줄 값마다의 판 속(`issue_vals.panels`) — 못 그리면 까닭을 남기고 빈 사전이다. 그때 값은 글자로만 선다(화면은 선다)."""
    try:
        import issue_vals     # 함수 안 — 순환(`_tail_row` 와 같다)
        conn = tracker.connect()
        try:
            return issue_vals.panels(conn, row, token=token, team=team, projs=projs, linked=linked, repo=repo, judged=judged,
                                     live=sessguard.live_bound(conn, row["id"], rows or []),
                                     asks=len(tracker.unanswered_decisions(conn, row["id"])))
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 값 판을 못 그렸다(#{row['id']}): {_exc_line(e)}", file=sys.stderr, flush=True)
        return {}


def _usage_line(iid):
    """⋯ 정보 줄 끝의 토큰 사용량 화면 이 이슈 상세 링크(이슈 #20436) — 이슈 패널 끝(`flow_view.usage_link`)과 같은 길이다."""
    import flow_view     # 함수 안 — flow_view 가 이 모듈을 부른다(순환)
    return flow_view.usage_link(iid)


def _head_more(*, fold, summary, metas, next_btn, asker="", cu="", watch=""):
    """상세 머리의 ⋯(이슈 #2309 판단 3) — 옵션 바꿔 띄우기(띄울 차례가 아닐 때), 요약설명, 「다음으로」, 정보 줄, 옮기기 줄(`asker`, 이슈
    #20259 판 C)의 차례다. 고객 단추(`cu`, 이슈 #20796)는 「다음으로」 뒤이고 칸에서 물러난 지켜보기 줄(`watch`, 이슈 #20791)이 그 뒤다. `details` 라 스크립트가 없어도 열리고, 넓은 화면에서는 단추
    아래에 뜬 칸이다. 인자는 모두 이미 그린 마크업이고 빈 글이면 그 칸이 없다."""
    return ('<details class="id-more" id="imore"><summary aria-label="더 보기" data-pc data-pact="id-more"' + ui.tip("더 보기 — 옵션 바꿔 띄우기 · 요약설명")
            + f'>{ui.icon("more_horiz")}</summary><div class="id-mpanel">{fold}{summary}{next_btn}{cu}{watch}{metas}{asker}</div></details>')


# 이슈 상세 「이 화면」 칸(이슈 #20111 판 4, 시안 결정 47) — 자주 쓰는 차례다. `ui.seat` 이 아랫줄 오른쪽 끝(엄지 쪽)에 대화, 윗줄에 완료를
# 앉힌다. 칸은 모두 머리의 손잡이(`data-pact="id-<열쇠>"`)를 대신 누른다 — 대화는 면 탭(`talkview.faces_nav`)이라 폰에서 `location.replace`
# 로 가고(뒤로 한 번이면 이슈에 들어오기 전 화면, 판 4 결정 49 — 주소 칸이면 `{fab:2}` 기록 칸이 남는다), 완료·편집·고정·⋯ 는 폰에서 걷고
# (`data-pc`), 설정 줄은 값을 보이므로 남는다. 「지금 할 일」의 이름·아이콘은 머리 줄의 주 동작 단추에서 온다(`next_view.mark_go`) — 여기
# 이름과 아이콘은 표의 자리다. 아이콘 열은 `icon_scan._constant_icons` 가 이 표를 읽는다. 칸 차례·켜짐은 web/idacts.js 도 안다.
DETAIL_ACTS = (("talk", "대화", "chat"), ("pin", "고정", "push_pin"), ("go", "지금 할 일", "flag"),
               ("close", "안 하고 닫기", "do_not_disturb_alt"), ("edit", "편집", "edit"), ("more", "더 보기", "more_horiz"), ("set", "이슈 설정", "tune"),
               ("cu", "고객 고치기", "person_search"), ("done", "완료로 닫기", "check_circle"),
               ("watch", livewatch_view.NAME, livewatch_view.ICON))
PIN_OFF = "고정 해제"
# 상세 머리의 아이콘만 단추(단추 규칙 #20278 어긋남 40) — 글 이름은 뜻 사전의 것이고, 고정됨은 이름이 아니라 `aria-pressed`·FILL 이 말한다.
# 폰의 칸(위 `PIN_OFF`)은 글자 항목이라 「고정 해제」로 바꿔 부른다. `web/idacts.js` 의 `put` 이 같은 글을 쓴다(그물 `tests/test_issue_acts.py`)
PIN_NAME = "고정"
PIN_TIP_OFF = "고정 — 상태와 무관하게 목록 맨 위에 고정한다 — 미뤄도 까먹지 않는다"
PIN_TIP_ON = "고정 — 고정돼 있다. 누르면 풀려 목록 정렬이 원래대로 돌아간다"
EDIT_NAME = "편집"
EDIT_TIP = "편집 — 제목·본문과 분류·날짜·연결을 이 자리에서 고친다"


def detail_acts(iid, *, pinned, go=None, done=True, close=False, cu=False, watch=None):
    """이슈 상세의 「이 화면」 칸(`ui.page(acts=…)`). go: 머리 줄 주 동작의 (이름, 아이콘) — 없으면 그 칸이 없다. done: 머리에 완료 단추가
    섰나 — 닫힌 이슈는 완료 칸이 없다. close: 나를 기다리는 받은 요청이라 머리 줄에 「안 하고 닫기」가 섰나(`issues.recv_waiting`). 고정한 이슈는 「고정 해제」이고 눌린 상태는 `ui.page(act_pressed={"pin": …})` 다.
    watch: 이 일 지켜보기(이슈 #20791)가 켜졌나 — 지켜볼 수 없는 이슈는 None 이고 칸이 없다. 칸이 `ui.ACTS_MAX` 를 넘으면 고객 고치기가, 그래도 넘으면
    지켜보기가 더 보기로 물러난다(`web/idacts.js` 의 `sync` 가 같은 규칙이다)."""
    out, fixed = [], 5 + bool(go) + bool(done) + bool(close)      # 늘 서는 다섯(대화·고정·편집·더 보기·이슈 설정)
    watched = watch is not None and fixed < ui.ACTS_MAX
    for key, name, ic in DETAIL_ACTS:
        if key == "go":
            if go:
                out.append((key, go[0], go[1], f"id-{key}"))
        elif key == "done":
            if done:
                out.append((key, name, ic, f"id-{key}"))
        elif key == "close":
            if close:
                out.append((key, name, ic, f"id-{key}"))
        elif key == "cu":
            # 고객을 알아본 이슈만 — 못 알아본 것은 더 보기에만 선다. 자리가 없을 때도 더 보기에만
            if cu and fixed + watched < ui.ACTS_MAX:
                out.append((key, name, ic, f"id-{key}"))
        elif key == "watch":
            if watched:
                out.append((key, livewatch_view.NAME_ON if watch else name, ic, f"id-{key}"))
        else:
            out.append((key, PIN_OFF if key == "pin" and pinned else name, ic, f"id-{key}"))
    return tuple(out)


# 폰은 머리의 완료·편집·고정·⋯ 를 걷고(`data-pc`) 「이 화면」 칸이 대신 누른다 — 스크립트가 없으면 칸이 못 누르므로 머리에 되살리고
# 「이 화면」 절을 걷는다(`codeview._FILEHEAD_NOSCRIPT` 와 같은 꼴). 값은 셸 `.id-hacts .btn`·`web/idhead.css` `.id-more>summary` 의 것.
_HEAD_NOSCRIPT = ('<noscript><style>@media (max-width:1179px) and (pointer:coarse){'
                  'body:not(.nochrome,.slot) .id-hacts .btn[data-pc]{display:inline-flex}'
                  'body:not(.nochrome,.slot) .id-more>summary[data-pc]{display:flex}.fabhere{display:none}}</style></noscript>')


# 이슈 상세 띄우기 접이의 「바꾸기」(이슈 #20028 결정 67) — 폰은 저장소 시트, 그 밖은 설정 칸의 「저장소」 줄(`#irepo-row`)을 가리킨다
# (스타일이 하나만 보인다). 스크립트가 있으면 둘 다 꼬리 줄의 저장소 판을 연다(web/idvals.js). 「지금 할 일」 줄에는 없다 — 바로 위 꼬리 줄의 「저장소」가 같은 목록을 연다(이슈 #20621 결정 33)
REPO_CHANGE = ('<a class="rk-btn rk-nar" href="#irepo" data-sheet>바꾸기</a>'
               '<a class="rk-btn rk-wide" href="#irepo-row">바꾸기</a>')


def repo_facts(conn, row, rows=None):
    """이슈의 저장소 재료 — (`repo_pick.state`, 저장소 판정 목록). `rows` 는 산 세션 등록부(`_registry_once`)다. 못 재면 (None, []) — 설정 줄과
    띄우기 줄만 빠지고 화면은 선다. 못 띄우는 저장소는 그때도 서버(`repos.launch_cwd`)가 거절한다."""
    try:
        judged = repo_state.judge_all(conn, asks_trust=driver.launches_claude(conn, row["id"]))
        return _repo_there(conn, repo_pick.state(conn, row, judged, sessguard.live_bound(conn, row["id"], rows or []))), judged
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 저장소 읽기 실패(#{row['id']}): {_exc_line(e)}", file=sys.stderr, flush=True)
        return None, []


def _repo_there(conn, st):
    """다른 PC 에 뜰 이슈면 저장소의 판정을 그 PC 의 것으로 바꾼다(이슈 #20676) — 관제소 PC 에 폴더가 없어도 거기서 뜬다. 관제소 PC 에 뜨거나 어디에 뜰지
    못 읽었으면 그대로이고, 다른 PC 가 없으면 SQL 이 없다."""
    path = why = ""
    try:
        if not sessguard.may_block():
            return st
        with tracker.hand_press(preview=True):
            home = sessguard.launch_pc(conn, st["iid"])
        if not home:
            return st
        path = repos.launch_cwd(conn, st["iid"], executor_id=home)
    except (sessguard.RegistryError, repos.UndecidedRepo):
        return st
    except repos.NoLaunchRepo as e:
        why = e.why or str(e)
    return repo_pick.there(st, home, path, why)


def _repo_sheet(token, st, judged):
    """저장소 시트 `#irepo`(이슈 #20028 결정 26·27·64) — 폰에서 「바꾸기」가 연다(CSS `:target`, 설정 시트 `#iset` 과 같은 길).
    차례는 산 세션 안내, 출처와 팀 글, 목록, 「저장소 화면 열기」다."""
    live = (f'<div class="rk-fix"><h3>{ui.icon("info")}지금 세션은 옮겨 가지 않는다</h3><p>{ui.esc(repo_pick.live_text(st["live"]))}</p></div>'
            if st["live"] else "")
    return ('<section class="rk-sheet" id="irepo" aria-label="저장소 고르기" data-sheet-target data-rk-part="sheet">'
            f'<div class="rk-sh"><b>#{st["iid"]} 저장소 고르기</b>'
            f'<a class="rk-x" href="#_" data-sheet aria-label="닫기">{ui.icon("close")}</a></div>'
            f'{live}<p class="rk-tail rk-from">{ui.esc(repo_pick.origin_text(st))}</p>{repo_pick.form(st, judged, token)}'
            f'<a class="rk-btn" href="{ui.url("/repos")}">저장소 화면 열기</a></section>'
            '<a class="rk-scrim" href="#_" data-sheet tabindex="-1" aria-hidden="true"></a>')


def _repo_row(token, st, judged, dup=True):
    """설정 칸의 「저장소」 줄(결정 67) — 폰에서는 설정 시트 안에 선다(이슈 #2309). 저장소 시트와 같은 목록이고,
    다시 그려도 편 채로 있게 값과 속만 바꾼다. `dup` 은 꼬리 줄에 저장소 단추가 섰나(`_side_settings` 의 `kvr-dup`)."""
    live = '<p class="rk-tail rk-from">지금 세션은 옮겨 가지 않는다. 새로 띄우는 세션부터 바뀐다.</p>' if st["live"] else ""
    return (f'<details class="kvr rk-row{" kvr-dup" if dup else ""}" data-keep="iset-repo"><summary data-v-open="repo"><span class="k">저장소</span>'
            f'<span class="v" data-rk-part="row-v"><span>{repo_pick.value(st)}</span></span>'
            f'<span class="gear" aria-hidden="true">{ui.icon("expand_more")}</span></summary>'
            f'<div class="rk-slim" id="irepo-row" data-rk-part="row">{live}'
            f'<p class="rk-tail rk-from">{ui.esc(repo_pick.origin_text(st))}</p>{repo_pick.form(st, judged, token)}</div></details>')


def _archived_row(token, row, back):
    """설정 블록의 「보관」 줄(이슈 #20619) — 보관 중인 이슈에만 선다. 보관한 이슈는 작업 목록에 안 서니 꺼내는 길이 여기 하나다. 다시 챙길 날이
    걸린 이슈는 머리의 「날짜 다시 잡기」가 맡는다(`tracker.unarchive` 도 그런 이슈는 안 푼다)."""
    until = row.get("archived_until") or ""
    if row["state"] == "done" or recheck.on(row) or until <= tracker.today_str():
        return ""
    return (f'<form class="kvr rc-krow" action="{ui.base()}/issues/{row["id"]}/unarchive" method="post"><span class="k">보관</span>'
            f'<span class="v">{ui.esc(until[5:])} 까지</span>' + ui.hidden("token", token) + ui.hidden("back", back) + ui.hidden("stay", "1")
            + f'<button type="submit" class="btn sm ghost"{ui.tip("지금 대기로 되돌린다 — 기한을 기다리지 않는다")}>'
            f'{ui.icon("inventory_2")} 보관 해제</button></form>')


def _side_settings(token, row, back, projs, linked, team=None, repo_row="", state_pill="", panels=()):
    """상세 사이드바 맨 위 설정 블록(이슈 #1080, 계획서 #1055 §3.5).

    값 한 줄이 `<details>` 하나다 — 펴면 그 칸 하나짜리 폼이 `/issues/<id>/set` 으로 간다(JS 없음).
    편집 폼 전체를 다시 내지 않는 이유는 `handle_set` 머리말에 있다. 폰(700px 이하)에서는 블록이 숨고
    머리의 꼬리 줄(`_tail_row`)이 `#iset` 으로 가면 아래 시트로 뜬다(CSS `:target`). `repo_row` 는 태그 앞에 서는 「저장소」 줄(`_repo_row`)이다.
    꼬리 줄에서 고르는 값의 줄(`kvr-dup`)은 옆 칸에서는 스크립트가 감추고 시트에는 다 선다(`web/idhead.css`) — 남는 것은 부류·태그·마감·약속일·
    다시 챙길 날이다. `panels` 는 판을 그린 값의 열쇠(`_value_panels`)다 — 판이 없으면 꼬리 줄에 단추도 없으니 그 줄은 감추지
    않는다. 줄의 `summary` 는 `data-v-open` 으로 같은 판을 가리킨다.
    줄마다 값과 폼을 따로 다시 그린다(`data-rk-part`) — 판에서 고르면 바로 저장하고 그 줄만 바꾼다(`web/idvals.js`). 저장소를 고른
    뒤에는 태그 줄만 바꾼다(`web/repopick.js`): 옛 값이 남은 칸을 저장하면 고르기 전 저장소로 돌아간다."""
    iid = row["id"]

    def kv(label, value, fields, key, names):
        # 저장할 칸 이름을 `set` 으로 따로 싣는다 — 브라우저 POST 는 빈 칸을 아예 안 보내므로(parse_qs),
        # 칸 자신의 키로 「실렸다」를 가르면 비운 마감·태그·담당이 「안 실림」이 되어 못 지운다(최종 리뷰 I-1).
        dup = " kvr-dup" if key in ("state", "prio", "size", "owner", "assignee", "proj") and key in panels else ""
        return (f'<details class="kvr{dup}" data-keep="iset-{key}"><summary data-v-open="{key}">'
                f'<span class="k">{label}</span><span class="v" data-rk-part="{key}-v">{value}</span>'
                f'<span class="gear" aria-hidden="true">{ui.icon("expand_more")}</span></summary>'
                f'<form class="kvform" action="{ui.base()}/issues/{iid}/set" method="post" data-stay data-rk-part="{key}"'
                f' data-draft="issue-set:{iid}:{key}">'
                + ui.hidden("token", token) + ui.hidden("back", back)
                + "".join(ui.hidden("set", n) for n in names) + fields
                + '<div class="btns"><button type="submit" class="btn sm"'
                + ui.tip(f"{label}만 저장한다 — 다른 칸은 그대로다")
                + '>저장</button></div></form></details>')

    none = '<span class="none">없음</span>'
    size_v = (f'{ui.esc(row["size"])} · {ui.esc(tracker.SIZE_LABEL.get(row["size"], "?"))}'
              if row.get("size") else '<span class="none">미지정</span>')
    if row.get("sessions"):
        size_v += f' · 예상 판수 {row["sessions"]}'
    kind_v = ui.esc(plainchat.NAME if tracker.is_chat(row) else tracker.KIND_LABEL.get(row["kind"], row["kind"]))
    if row.get("maint"):
        kind_v += " " + ui.pill("warn", "유지보수")
    tags = [t for t in (row.get("tags") or "").split(",") if t.strip()]
    tags_v = " ".join(f'<span class="tag">#{ui.esc(t.strip())}</span>' for t in tags) or none
    proj_v = " · ".join(ui.esc(p["name"]) for p in linked) or none
    dates_v = (f'마감 {ui.esc(row["due"] or "없음")} · 약속일 {ui.esc(row["promised"] or "없음")}')
    owner_lab = tracker.owner_labels()
    rows = [
        kv("상태", state_pill or _pill_for(row),
           _select("state", [(s, tracker.STATE_LABEL[s]) for s in tracker.STATES], row["state"]),
           "state", ("state",)),
        kv("우선순위", ui.esc(tracker.PRIO_LABEL.get(row["prio"], row["prio"])),
           _select("prio", [(p, tracker.PRIO_LABEL[p]) for p in tracker.PRIOS], row["prio"]),
           "prio", ("prio",)),
        # 미지정은 아직 판정 안 된 행에만 보인다 — 편집 폼과 같은 규칙(render_issue_detail 의 size 주석)
        kv("크기", size_v,
           _select("size", ([("", "미지정")] if not row["size"] else [])
                   + [(s, tracker.SIZE_LABEL[s]) for s in tracker.SIZES], row["size"] or ""),
           "size", ("size",)),
        kv("부류", kind_v,
           _select("kind", _kind_opts(row["kind"]), row["kind"])
           + _select("maint", [("0", "일반"), ("1", "유지보수")], str(row.get("maint") or 0)),
           "kind", ("kind", "maint")),
        kv("담당", ui.esc(owner_lab.get(row["owner"] or "", "미정")),
           _select("owner", [(o, owner_lab[o]) for o in tracker.OWNERS], row["owner"] or ""),
           "owner", ("owner",)),
        repo_row,
        kv("태그", tags_v,
           f'<input type="text" name="tags" value="{ui.esc(row["tags"])}" placeholder="태그(콤마)">',
           "tags", ("tags",)),
    ]
    if team and team["people"] is not None:
        # 팀 담당(이슈 #2294 판 C 3.9) — 팀 이슈에만. 고를 수 있는 것은 켜진 팀 사람과 「없음」이고, 지금 담당이 꺼진
        # 사람이면 그 값을 그대로 보이되 고를 목록에는 넣지 않는다(저장하면 바뀐다). 「담당」(맡는 방식)과 다른 칸이다.
        cur = row.get("assignee") or ""
        opts = [("", "없음")] + [(p, p) for p in team["people"]]
        if cur and cur not in team["people"]:
            opts.insert(1, (cur, f"{cur}(꺼짐)"))
        rows.append(kv("팀 담당", ui.esc(team["mark"].replace("팀 · ", "", 1)),
                       _select("assignee", opts, cur), "assignee", ("assignee",)))
    if projs:
        # 프로젝트가 하나도 없는 설치는 칸도 없다(_project_checks 와 같은 논거)
        rows.append(kv("프로젝트", proj_v,
                       _project_checks(projs, {p["id"] for p in linked}),
                       "proj", ("projects",)))
    rows.append(kv("마감·약속일", dates_v,
                   _fld("마감", f'<input type="date" name="due" value="{ui.esc(row["due"] or "")}">')
                   + _fld("약속일", f'<input type="date" name="promised" '
                                  f'value="{ui.esc(row["promised"] or "")}">'),
                   "dates", ("due", "promised")))
    import recheck_view     # 함수 안 — recheck_view 가 이 모듈을 싣는다(순환)
    # 보관 줄도 이 조각 안이다 — 다시 챙길 날을 걸거나 지우면 「보관 해제」가 서거나 사라진다(이슈 #20619)
    rows.append(f'<div data-rk-part="rc-row">{_archived_row(token, row, back)}'
                f'{recheck_view.settings_row(row, today=tracker.today_str())}</div>')      # 안 걸린 이슈의 입구(이슈 #20485 5-2)
    # `data-sheet-target` — 폰에서 `#iset:target` 이 아래 시트로 뜰 때 fresh.js 가 「열린 시트」로 세는 표지(이슈 #20004).
    # 해시 앵커(`#idec` 등)는 시트가 아니라 안 단다.
    return ('<section class="sblk kv" id="iset" aria-label="설정" data-sheet-target>'
            '<div class="isethead"><b>설정</b>'
            '<a class="btn ghost sm" href="#_" data-sheet>닫기</a></div>'
            + "".join(rows) + '</section>')


def composer_tabs(name, tabs, extra=""):
    """작성칸 탭 묶음 — 라디오 + CSS 로 갈려 JS 없이 돈다(이슈 #1080). 탭이 JS 에 기대면 안 된다(흐름 상세 패널처럼
    `innerHTML` 로 끼우는 자리에서도 돌게). tabs: [(이름, 본문, 종류)] 이고 첫 탭이 기본이다. 종류는 pane 의
    `cp-<종류>` class 다 — 자리(`cpN`, CSS 가 쓴다) 대신 이것으로 찾는다(`web/flow.js` 의 탭 되살리기).
    name 은 문서 안에서 겹치지 않는 라디오 이름이다."""
    # 라디오에 `data-fresh-ignore`(이슈 #20004) — 탭을 고른 것은 친 글이 아니라, 안 달면 둘째 탭을 고른 화면이 fresh.js 에
    # 늘 「친 것 있음」으로 굳어 스스로 다시 받지 않는다. 감싸는 `.composer` 에 달면 그 안 textarea 의 친 글까지 빠진다.
    radios = "".join(
        f'<input type="radio" class="ctab" name="{name}" id="{name}-{n}"'
        f'{" checked" if n == 1 else ""} aria-label="{lb}" data-fresh-ignore>'
        for n, (lb, _h, _k) in enumerate(tabs, 1))
    labels = "".join(f'<label for="{name}-{n}">{lb}</label>'
                     for n, (lb, _h, _k) in enumerate(tabs, 1))
    panes = "".join(f'<div class="cpane cp{n} cp-{k}" data-tab="{name}-{n}">{html}</div>'
                    for n, (_lb, html, k) in enumerate(tabs, 1))
    return (f'<div class="composer" role="group" aria-label="쓰기">{radios}'
            f'<div class="ctabs">{labels}</div>{panes}{extra}</div>')


def _composer(token, row, back, talk_line=""):
    """기록 머리 아래 「기록 쓰기」 접이(이슈 #20621 결정 10) — 단추는 CSS 가 머리 오른쪽에 앉히고, 펴면 그 아래에 작성칸이 선다.
    작성칸은 탭 둘(「댓글·결정 기록」·「후속 등록」, 이슈 #1080)이고 라디오 + CSS 로 갈려 JS 없이 돈다. 기록이 늘 첫 탭(기본)이다.
    세션에 보내기는 대화 면(`/issues/<id>/talk`, 이슈 #2245)이 맡는다 — `talk_line`(`talkview.talk_go`, 세션이 있을 때만 한 줄)은
    첫 탭의 글 칸 아래다.

    접어도 칸은 DOM 에 남아 쓰던 글이 산다(마킹이 `.tk-go` 도 여기서 읽는다). 글이 있으면 다시 받기는 web/fresh.js 가 미루고,
    빈 채로 편 것은 `data-fresh-ok` 라 안 막는다. 접이·초점은 web/idhead.js, `r` 은 web/keys.js(`data-wf-fold`)다."""
    iid = row["id"]
    # 「닫기」는 스크립트가 켠다(`hidden`) — 없으면 누를 것이 없고 접이 머리로 닫는다
    shut = '<button type="button" class="btn ghost" data-logw-close hidden>닫기</button>'
    log = ("댓글·결정 기록",
           f'<form action="{ui.base()}/issues/{iid}/log" method="post" data-stay data-draft="issue-log:{int(iid)}">'
           + ui.hidden("token", token) + ui.hidden("back", back)
           + '<textarea name="text" rows="3" '
             'placeholder="댓글·결정 — 여러 줄 가능" autocomplete="off" data-wd-compose></textarea>'
           + '<div class="btns"><button type="submit" class="btn wide"'
           + ui.tip("댓글·결정을 남긴다 — 발사되는 세션의 프롬프트에 처리 지침으로 실린다")
           + f'>기록</button>{shut}{talk_line}</div>'
           + ui.compose_hint("기록", esc_word="접기") + '</form>', "log")   # `r` 이 가는 칸 셋 가운데 하나(#2345 판단 24·25)
    tabs = (log, ("후속 등록", _followup_form(token, row, shut), "follow"))
    keys = ui.hotkeys_on()
    title = "댓글·결정 쓰기, 후속 등록" + (" — 글쇠 r" if keys else "")
    return ('<details class="logw" data-wf-fold="logw" data-fresh-ok>'
            f'<summary class="btn sm ghost" title="{title}">{ui.icon("edit_note")}<span class="logw-a">기록 쓰기</span>'
            f'<span class="logw-b">쓰던 글 있음</span>{"<kbd>r</kbd>" if keys else ""}</summary>'
            + composer_tabs(f"ctab{iid}", tabs) + '</details>')


def _registry_once():
    """이슈 상세가 한 번 읽는 세션 등록부 — `(산 세션 행들, 못 읽은 사유)`. 못 읽으면 `(None, 사유)`."""
    try:
        return sessguard.shown_rows(), ""
    except sessguard.RegistryError as e:
        return None, str(e) or "등록부를 못 읽었다"


def launched_toast(sessions, launched):
    """한 번 누름이 띄운 뒤의 토스트(이슈 #1487 결정 10) — `launched`(bg 앞 8자)가 최신 세션 행(`sessions` 는 새것부터)과
    같을 때만 「N회차(bg)를 띄웠다」. 숨긴 채 싣고 `web/launch.js` 가 4초 보인다 — 스크립트가 안 돌면 머리 줄 글과 세션 칸
    새 행이 확인이다. 값이 낡았거나(새로 고침·다른 탭이 또 띄움) 꼴이 틀리면 싣지 않는다."""
    if not re.fullmatch(r"[0-9a-f]{8}", launched or "") or not sessions:
        return ""
    if (sessions[0].get("bg_id") or "")[:8] != launched:
        return ""
    return (f'<div class="toast lt" role="status" data-launched="{launched}" hidden>{ui.icon("check_circle")} '
            f'{len(sessions)}회차({launched})를 띄웠다</div>')


# 「화면 보내기」 창이 본문에 적는 줄들(`web/screensend.js` `bodyText`)을 글자까지 맞춘다 — 카드가 걷어 내는 줄에 다른 글이 숨지 못하게.
# 짝이 맞는지는 tests/test_screensend_recv.py 가 잰다
_SENT = re.compile(r"^화면: (\S*)(?: \((.*)\))? · ([1-9][0-9]{0,4})×([1-9][0-9]{0,4})\n자리: \(화면 전체\)"
                   r"(?:\n(그림 없음)\((?:사람이 뺐다|찍지 못했다)\)|\n그림에서 입력칸 ([1-9][0-9]{0,3})곳의 값을 가렸다)?"
                   r"(?:\n그림: (screen-[0-9]{8}-[0-9]{6}\.jpg))?$", re.M)
_PICTURE = re.compile(r"\.(?:jpe?g|png|gif|webp)$", re.I)          # `sessionchat.raster_type` 이 내는 형식
SENT_LATE = "그림이 아직 오지 않았다. 나중에 이슈를 다시 열면 보인다."
SENT_LOST = "보낸 사람이 그림을 올리지 못했다. 저절로 오지 않으니 다시 받아야 한다."
SENT_NONE = "그림 없이 보냈다"
SENT_FAIL = "그림을 가져오지 못했다"
SENT_AGAIN = "다시 가져오기"


def sent_screen(body):
    """화면 보내기 본문 → `{"hit", "text", "path", "title", "w", "h", "left", "masked", "pic", "rest"}`(순수). `hit` 은 창이 적은 줄을 찾았나, `left`
    는 그림을 안 보냈다고 적혔나다. 앞뒤로 글이 더 붙었으면 `text` 와 `rest` 에 남고, 못 찾으면 `text` 가 본문 그대로다. 남이 쓴 글이라 값은
    믿지 않는다. 걷은 줄의 값은 카드가 빠짐없이 보여야 한다(`_sent_card`)."""
    body, m = (body or "").replace("\r\n", "\n"), None
    for m in _SENT.finditer(body):               # 요청 글에 같은 꼴이 있어도 창이 적은 것은 마지막 것이다
        pass
    if m is None:
        return {"hit": False, "text": body.strip(), "path": "", "title": "", "w": 0, "h": 0, "left": False, "masked": 0, "pic": "", "rest": ""}
    return {"hit": True, "text": body[:m.start()].strip(), "path": m[1], "title": m[2] or "", "w": int(m[3]), "h": int(m[4]), "left": bool(m[5]),
            "masked": int(m[6] or 0), "pic": m[7] or "", "rest": body[m.end():].strip()}


def _sent_by(conn, row):
    """(보낸 사람, 나를 기다리나). 남이 화면 보내기로 보낸 이슈면 「~ 님이 보낸 화면」 카드가 서고 띄우거나 닫은 뒤에도 같다. 아니면 빈 글이다.
    기다리나는 받은 요청이고 열려 있나다 — 세션 기록은 팀 서버로 안 가서, 이 콘솔에 세션이 없다는 것만으로는 아직 안 띄운 것이 아니다."""
    by, me = row.get("created_login") or "", tracker.setting_get(conn, "team.login") or ""
    sent = (row.get("src_kind"), row.get("src_detail")) == tracker.SCREEN_SEND_SRC
    if not (sent and me and by and by.lower() != me.lower()):
        return "", False
    return by, recv_waiting(conn, row["id"])


def recv_waiting(conn, iid):
    """나를 기다리는 받은 요청인가 — 받은 요청(`tracker.received_clause`: 화면 보내기·마킹 보내기·팀 포털 마킹 요청)이고 열려 있고 세션이 안 붙었다.
    「안 하고 닫기」(`next_view`)가 서는 조건이자 카드가 본문을 쓰인 그대로 보이는 조건이다. 팀원 요청(`tracker.is_ask`)은 받은 요청 목록에는 서도
    여기서 뺀다 — 서버가 일반 닫기를 409 `use_ask` 로 막고 요청 카드는 따로 선다(이슈 #20494)."""
    return conn.execute("SELECT 1 FROM issue_task WHERE id=? AND state='open' AND NOT " + tracker.ask_clause(conn, "issue_task")
                        + " AND " + tracker.received_clause(conn, "issue_task.id"), (int(iid),)).fetchone() is not None


def _recv_of(conn, row):
    """(갈래, 보낸 사람, 나를 기다리나) — 갈래는 `tracker.sent_src` 의 `screen`·`mark`·`portal` 이고 받은 카드가 설 이슈가 아니면 빈 글이다.
    내가 마크 묶음을 보낸 이슈는 같은 카드가 서되(판단 19) 보낸 사람이 빈 글이다 — 카드 제목이 「내가 찍은 곳」이 된다."""
    kind = tracker.sent_src(row)
    if kind == "screen":
        by, waiting = _sent_by(conn, row)
        return (kind, by, waiting) if by else ("", "", False)
    if not kind:
        return "", "", False
    by, me = tracker.sender_of(row), tracker.setting_get(conn, "team.login") or ""
    if kind == "mark" and me and by.lower() == me.lower():
        return kind, "", False
    return (kind, by, recv_waiting(conn, row["id"])) if by else ("", "", False)


def _sent_file(files, pic, sessions):
    """보낸 그림의 첨부 행, 없으면 None. 첨부 번호는 올라가며 바뀌어 이름으로 찾는다. 그 이름이 없으면 나중에 붙인 그림 가운데 첫 것이다 —
    증적과 첫 회차 뒤에 붙은 것은 세션이 만든 그림이라 빼고 본다."""
    rows = sorted(files, key=lambda f: f["id"])
    same = next((f for f in rows if pic and f["name"] == pic), None)
    first = min((s["created"] or "" for s in sessions), default="")
    return same or next((f for f in rows if _PICTURE.search(f["name"] or "") and not f.get("evidence")
                         and (not first or (f["created"] or "") < first)), None)


def _sent_card(row, by, waiting, files, logs, sessions):
    """「<보낸 사람> 님이 보낸 화면」(이슈 #20110 판단 50) — 이슈 본문 자리에 서는 그림, 화면 이름과 주소, 크기, 가린 칸 수와 본문.

    나를 기다리는 요청(`waiting`)은 요청 글을 쓰인 그대로 보인다. markdown 은 주석 줄을 감추는데 세션은 그 글을 읽는다 — 띄울지 정하는 사람이
    다 보아야 한다. 창이 적은 줄만 걷어 사실 칸으로 옮긴다. 그 밖(띄운 것, 닫힌 것, 남이 맡은 것)은 그림과 사실 칸뿐이고 본문은 그 아래에
    부르는 쪽이 다른 이슈와 똑같이 세운다 — 일하는 세션이 본문을 고쳐 써서 줄을 걷으면 글이 깨진다.

    그림은 본문이 아니라 첨부에서 읽는다. 누르면 덮개이고(`web/talkmedia.js`), 못 가져왔으면 그 칸이 「다시 가져오기」다. 주소는 글자로만
    둔다 — 보낸 사람 콘솔의 주소라 내 콘솔에서는 다른 것이 열린다."""
    import newissue          # 늦은 import — newissue 가 이 모듈을 싣는다
    s = sent_screen(row["body"])
    f = _sent_file(files, s["pic"], sessions)

    def none(ic, text):
        return f'<div class="sp-shot none">{ic}<span>{ui.esc(text)}</span></div>'
    if f is not None:
        path = f'/issues/{int(row["id"])}/file/{int(f["id"])}/img'
        size = f' width="{s["w"]}" height="{s["h"]}"' if s["hit"] and f["name"] == s["pic"] else ""
        box = (f'<div class="sp-shot" data-flow><a class="tm-shot" href="{ui.url(path)}" data-shot="{ui.url(path)}" target="_blank" rel="noopener"'
               f' data-fail="{SENT_FAIL}" data-again="{SENT_AGAIN}" title="크게 보기"><img{size} alt="{ui.esc(by)} 님이 보낸 화면"'
               f' src="{ui.url(path)}"></a></div>')
    elif s["pic"]:
        lost = any((e.get("text") or "").startswith(newissue.FAIL_HEAD) and s["pic"] in e["text"] for e in logs)
        box = none(ui.icon("report_problem"), SENT_LOST) if lost else none(ui.icon("schedule"), SENT_LATE)
    else:
        box = none(ui.icon("image"), SENT_NONE) if s["left"] else ""
    facts = []
    if s["hit"]:
        facts = [("화면", " · ".join(x for x in (s["title"], s["path"]) if x)), ("크기", f'가로 {s["w"]}, 세로 {s["h"]}')]
    if s["masked"]:
        facts.append(("가린 값", f'입력칸 {s["masked"]}곳'))
    if f is None and s["pic"]:
        facts.append(("그림", s["pic"]))
    elif f is not None and (s["pic"] or s["left"]) and f["name"] != s["pic"]:
        facts.append(("그림", f'{f["name"]} (나중에 붙은 것)'))
    dl = "".join(f"<dt>{k}</dt><dd>{ui.esc(v)}</dd>" for k, v in facts)
    head = f'<h2 class="sp-h">{ui.esc(by)} 님이 보낸 화면</h2>'
    card = f'<div class="sentpic">{box}' + (f"<dl>{dl}</dl>" if dl else "") + '</div>' if box or dl else ""
    if waiting:
        text, rest = (f'<p class="sp-text">{ui.esc(t)}</p>' if t else "" for t in (s["text"], s["rest"]))
        return head + text + card + rest
    return head + card if card else ""


MARK_CROP_MIN = 480                 # 찍은 자리 둘레로 오려 보이는 폭(판단 25, 시안 반응으로 정한 값)
MARK_EXCERPT_MAX = 40


def _mark_crop(m, aspect=16 / 9):
    """마크의 그림을 칸(가로세로 `aspect`)에 넣는 `<img>` 스타일(`width`·`left`·`top`, 칸 폭의 %) — 찍은 자리 둘레 `MARK_CROP_MIN`px 만 보인다(판단 25).
    자리가 그보다 넓으면 줄이지 않고 왼쪽 위에 맞춘다. 자리나 창 크기를 모르면 그림 전체를 왼쪽 위 기준 폭 100% 로 둔다. 그림 크기가 창과 같은 비율이면
    몇 배로 찍혔든 같은 값이다."""
    vw, vh, r = int(m["vw"]), int(m["vh"]), m["rect"]

    def g(v):
        return f"{round(v, 2) + 0.0:g}%"
    if not (r and vw and vh):
        return "width:100%;left:0%;top:0%"
    w = min(vw, max(MARK_CROP_MIN, min(MARK_CROP_MIN * 1.25, max(r[2] + 48, (r[3] + 32) * aspect))))
    h = w / aspect
    x = max(0, min(vw - w, r[0] - 24 if r[2] + 48 > w else r[0] + r[2] / 2 - w / 2))
    y = max(0, min(vh - h, r[1] - 16 if r[3] + 32 > h else r[1] + r[3] / 2 - h / 2))
    return f"width:{g(vw / w * 100)};left:{g(-x / w * 100)};top:{g(-y / h * 100)}"


def _mark_place(m):
    """마크의 「어느 화면」 줄 — 포털 마크는 화면 이름이 그 화면으로 가는 링크(`http`·`https` 만), 나머지는 「이름 · 주소」 글자만이다. 주소는 보낸 사람 콘솔의
    것이라 내 콘솔에서는 다른 것이 열린다."""
    name = m["title"] or m["path"]
    if m["portal"]:
        if re.match(r"https?://", m["path"], re.I):
            return (f'<a href="{ui.esc(m["path"])}" target="_blank" rel="noopener"' + ui.tip("팀 포털에서 연다")
                    + f'>{ui.icon("open_in_new")}{ui.esc(name)}</a>')
        return ui.esc(name)
    return ui.esc(" · ".join(x for x in (m["title"], m["path"]) if x))


def _mark_said(m):
    """마크나 자리의 「누른 곳」 글(40자까지) — 화면 전체면 그 말, 둘 다 아니면 빈 글."""
    if m["excerpt"]:
        ex = m["excerpt"] if len(m["excerpt"]) <= MARK_EXCERPT_MAX else m["excerpt"][:MARK_EXCERPT_MAX - 1] + "…"
        return f"누른 곳 「{ui.esc(ex)}」"
    return "화면 전체" if not m["selector"] and not m.get("portal") else ""


def _mark_nopic(m):
    return "" if not m["nopic"] else "그림 없이 보냈다" if m["nopic"] == "user" else "그림을 찍지 못했다"


def _mark_spots(k, m, shot_of):
    """자리가 둘 이상인 마크(이슈 #20568 판 4)의 카드 줄 — 번호와 메모는 하나이고, 그 밑에 화면마다 이름 한 줄과 그 화면의 자리들이 선다. 자리는
    번호와 자리 메모, 누른 곳의 글, 오린 그림이다. 화면은 본문의 차례이고 자리 번호는 찍은 사람이 본 번호 그대로다."""
    out = []
    for si, c in enumerate(m["screens"]):
        out.append(f'<p class="mk-w mk-sc">{_mark_place({**c, "portal": 0})}</p>')
        for p in (p for p in m["places"] if p["s"] == si):
            vw, vh = p["shell"] or p["win"] or (c["vw"], c["vh"])        # 그림은 좌표를 잰 창의 것이다
            shot = shot_of({**p, "vw": vw, "vh": vh}, f'{k}번 마크 자리 {p["n"]}')
            say = " · ".join(x for x in (_mark_said(p), _mark_nopic(p)) if x)
            out.append(f'<div class="mk-c mk-p{" pic" if shot else ""}">' + (f'<div class="mk-shot">{shot}</div>' if shot else "")
                       + f'<div><p class="mk-pn"><b>자리 {p["n"]}</b>{" " + ui.esc(p["note"]) if p["note"] else ""}</p>'
                       + (f'<p class="mk-w">{say}</p>' if say else "") + '</div></div>')
    return (f'<div class="mk-m"><span class="mk-n">{k}</span><div class="mk-ps"><p class="mk-memo">{ui.esc(m["memo"])}</p>{"".join(out)}</div></div>')


def _mark_raw(marks):
    """카드 끝 접이의 글 — 세션이 읽는 선택자와 좌표(판단 24). 마크마다 번호와 자리, 누른 곳의 글 온전히, 좌표와 창 크기. 자리가 둘 이상인 마크는
    번호 밑에 자리마다 선다."""
    out = []
    for k, m in enumerate(marks, 1):
        if "places" in m:
            rows = [f"{k}번"]
            for p in m["places"]:
                c = m["screens"][p["s"]]
                w = p["shell"] or p["win"] or ((c["vw"], c["vh"]) if c["vw"] else None)
                rows += [f'자리 {p["n"]} {p["selector"] or "(화면 전체)"}', *([f'「{p["excerpt"]}」'] if p["excerpt"] else []),
                         *(["{},{} · {}×{}".format(*p["rect"])] if p["rect"] else [])]
                if w:
                    rows[-1] += f' · {"셸 " if p["shell"] else ""}창 {w[0]}×{w[1]}'
            out.append("\n".join(rows))
            continue
        lines = [f'{k}번 {m["selector"] or "(화면 전체)"}']
        if m["excerpt"]:
            lines.append(f'「{m["excerpt"]}」')
        if m["rect"]:
            lines.append("{},{} · {}×{}".format(*m["rect"]))
        tail = (f' · 창 {m["vw"]}×{m["vh"]}' if m["vw"] else "") + (f' · 팀 포털 마크 #{m["portal"]}' if m["portal"] else "")
        out.append("\n".join(lines) + tail)
    return "\n\n".join(out)


def _mark_card(row, by, waiting, files, logs, sessions):
    """마킹 요청의 카드(이슈 #20442 판단 19·22~32) — 「<보낸 사람> 님이 찍은 곳 N」. 마크마다 번호, 그림, 메모, 화면과 누른 곳의 글(40자)이 찍은 차례로 서고,
    선택자와 좌표는 카드 끝 접이 하나다. 보낸 사람이 빈 글이면 내가 보낸 것이라 「내가 찍은 곳」이다(「안 하고 닫기」는 머리 줄 몫이고 여기엔 없다).

    그림은 찍은 자리 둘레만 오려 보이고(`_mark_crop`) 누르면 덮개다(`web/talkmedia.js`). 팀 포털 마크에는 그림이 없고 그 말을 한 번 한다. 그림이 안 왔으면
    칸을 비워 두지 않고 제목 밑 한 줄이 말한다 — 올리다 실패했다고 적힌 것은 「못 가져왔다」, 나머지는 「아직 안 왔다」(`_sent_card` 와 같은 갈래).
    「찍은 곳 N」은 마크가 아니라 자리 수이고, 자리가 둘 이상인 마크의 줄은 `_mark_spots` 다.

    본문을 마크로 못 읽으면(`markreq.parse` 가 None — 사람이 고쳤거나 다른 길의 글) 나를 기다리는 요청은 쓰인 그대로 보이고, 그 밖은 카드 없이 본문이 다른
    이슈와 똑같이 선다. 마크 글은 보낸 사람이 쓴 것이라 모두 이스케이프하고, 그림은 첨부를 이름으로 찾는다(순서나 모양으로 짐작하지 않는다)."""
    import newissue          # 늦은 import — newissue 가 이 모듈을 싣는다
    marks = markreq.parse(row["body"])
    portal = bool(marks) and any(m["portal"] for m in marks)
    who = "내가" if not by else f"{ui.esc(by)} 님이 팀 포털에서" if portal else f"{ui.esc(by)} 님이"
    if marks is None:
        if not waiting:
            return ""
        return (f'<h2 class="sp-h">{who} 찍은 곳</h2><p class="sp-text">{ui.esc((row["body"] or "").strip())}</p>')
    by_name = {f["name"]: f for f in sorted(files, key=lambda f: f["id"])}
    late = lost = 0
    rows = []

    def shot_of(m, name, alt=""):
        """그림이 왔으면 오려 보이는 링크, 아니면 빈 글이고 안 온 것을 센다."""
        nonlocal late, lost
        f = by_name.get(m["pic"]) if m["pic"] else None
        if f is not None:
            path = f'/issues/{int(row["id"])}/file/{int(f["id"])}/img'
            return (f'<a class="tm-shot mk-crop" href="{ui.url(path)}" data-shot="{ui.url(path)}" target="_blank" rel="noopener"'
                    f' data-fail="{SENT_FAIL}" data-again="{SENT_AGAIN}" title="화면 전체 보기" aria-label="{name} 화면 전체 보기">'
                    f'<img class="mk-img" alt="{alt or name + "의 화면"}" src="{ui.url(path)}" style="{_mark_crop(m)}">'
                    '<span class="mk-zoom">화면 전체 보기</span></a>')
        if m["pic"]:
            if any((e.get("text") or "").startswith(newissue.FAIL_HEAD) and m["pic"] in e["text"] for e in logs):
                lost += 1
            else:
                late += 1
        return ""
    for k, m in enumerate(marks, 1):
        if "places" in m:
            rows.append(_mark_spots(k, m, shot_of))
            continue
        shot = shot_of(m, f"{k}번", f"{k}번 마크의 화면")
        said, none = _mark_said(m), _mark_nopic(m)
        where = _mark_place(m) + (f"<br>{said}" if said else "") + (f" · {none}" if none else "")
        rows.append(f'<div class="mk-m"><span class="mk-n">{k}</span><div class="mk-c{" pic" if shot else ""}">'
                    + (f'<div class="mk-shot">{shot}</div>' if shot else "")
                    + f'<div><p class="mk-memo">{ui.esc(m["memo"])}</p><p class="mk-w">{where}</p></div></div></div>')
    say = ""
    if portal:
        say += f'<p class="mk-s">{ui.icon("info")}<span>팀 포털 마크에는 그림이 없다. 화면 이름을 누르면 그 화면이 열린다</span></p>'
    if lost:
        again = f'/issues/{int(row["id"])}?fresh=1'
        say += (f'<p class="mk-s bad">{ui.icon("report_problem")}<span>그림 {lost}장을 못 가져왔다</span>'
                f'<a class="btn sm ghost" href="{ui.addr(again)}">{SENT_AGAIN}</a></p>')
    if late:
        say += f'<p class="mk-s">{ui.icon("schedule")}<span>그림 {late}장이 아직 안 왔다. 오면 여기에 저절로 붙는다</span></p>'
    raw = (f'<details class="mk-raw"><summary>{ui.icon("expand_more")}세션이 읽는 선택자와 좌표</summary>'
           f'<pre>{ui.esc(_mark_raw(marks))}</pre></details>')
    return (f'<div class="mk-card" data-flow><h2 class="sp-h">{who} 찍은 곳 {sum(map(markreq.count, marks))}</h2>{say}{"".join(rows)}{raw}</div>')


def _around_entry(conn, row):
    """「그림으로 보기」를 세울까(이슈 #20806, 설정 `around.entry_min`). 대화와 조각에는 없다. 못 재면 링크만 빠진다 — 그림 때문에
    이슈 화면이 지면 안 된다."""
    if tracker.is_chat(row) or row["kind"] == "idea":
        return False
    try:
        return issuegraph.worth(conn, row["id"], int(defaults.get(conn, "around.entry_min", auth.acting_user())))
    except Exception as e:  # noqa: BLE001 — 잠긴 DB, 깨진 행
        print(f"[around] #{row['id']} 들머리를 못 쟀다: {type(e).__name__}: {e}", file=sys.stderr)
        return False


def render_issue_detail(token, iid, agents=None, agents_error="",
                        back="/issues", edit=False, editlog=0, renamed=None, look="", fresh=False, launched="",
                        rq="", upfail=False, repoed="", repoed_kind=""):
    """back: 이 상세를 연 화면(`?back=`) — 폼의 복귀 경로다(이슈 #36 소소).
    /plan 에서 들어와 [다음으로]를 눌렀는데 /issues 로 떨어지면, 방금 본
    타임라인이 어떻게 바뀌었는지 확인할 자리를 잃는다. 허용 목록은
    `safe_back`(BACKS) — 임의 경로는 /issues 로 접힌다.

    agents: console.live_agents() 가 낸 {bg id: 행} — None 이면 (console 의
    조회 실패) 상태 뱃지를 생략하고, `agents_error` 가 그 이유를 화면에 낸다
    (뱃지가 없는 것을 '세션 없음'으로 읽으면 안 된다).

    edit: 본문 카드를 편집 pane 이 펴진 채로 낸다(`?edit=1`) — '저장하고
    계속'이 여기로 돌아온다.

    editlog: 댓글·결정 로그 한 건을 편집 폼으로 낸다(`?editlog=<로그 id>`,
    이슈 #142 3항) — edit=1 과 같은 '펴진 채 렌더' 관용구다.

    renamed: 붙이기 302 가 실은 `?renamed=` (이슈 #378). 0 이면 "붙기는 했는데
    세션 이름은 못 고쳤다"를 토스트로 낸다 — `?added=` 와 같은 피드백 관용구고,
    값은 `console.do_GET` 이 숫자만 통과시킨 뒤 넘긴다(임의 문자열이 화면에
    오르면 안 된다).

    look: 한 번 누름이 띄우지 않고 돌려보낸 까닭(`?look=`, 이슈 #1487 결정 19) — `LOOKS` 안 값만 머리 줄이 한 번 그린다.
    저장하지 않는다. fresh: 「다시 재기」(`?fresh=1`) — 닿지 않는 자원 검사의 120초 캐시를 건너뛴다(결정 28).

    launched: 한 번 누름 성공 302 가 실은 뜬 세션의 bg 앞 8자(`?launched=`, 결정 10). 최신 세션 행과 같을 때만 토스트
    「N회차(bg)를 띄웠다」를 싣는다 — 띄우고 보이는 일은 `web/launch.js`, 주소에서 지우는 일은 `web/toast_url.js` 다.

    rq: 요건 조작 302 가 실은 알림 코드(`?rq=`, 이슈 #1556) — `req_card.toast_text` 가 꼴을 재고 한 줄 알림으로 바꾼다.
    꼴이 틀리면 아무것도 안 띄운다. 주소에서 지우는 일은 `web/toast_url.js` 다.

    repoed·repoed_kind: 기술지원 시작이 저장소를 바꾸고 보낸 302 의 앞 키와 갈래(이슈 #20028) — `repo_pick.moved_note` 가 값을 재고,
    알림은 `web/repopick.js`, 주소에서 지우는 일은 `web/toast_url.js` 다."""
    import flow_view   # 함수 안 — flow_view 가 이 모듈을 부른다(순환). 이슈 창 자산 태그(이슈 #20445)
    back = safe_back(back)
    look = look if look in LOOKS else ""
    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
        whos = customer_doors.issue(conn, row) if row else None      # 고객(이슈 #20796) — None 이면 아무것도 안 선다
        # 알림 경고 띠(이슈 #1108) — 목록 화면과 같은 조각을 머리에 싣는다.
        band = ui.sink_banner(notify.sink_health(conn)) if row else ""
        # 범위 밖 머리(이슈 #20179 판 4 작업 8, 판단 49) — 보이는 범위를 고른 동안만 이슈 범위를 읽는다(「전체」면 늘 빈 글)
        foreign = ui.foreign_head_of(conn, iid) if row else ""
        # row 가 없으면(404) 나머지 조회는 낭비 — 같은 conn 이 열린 동안 마저 읽는다.
        req_names = _req_names(conn) if row else []
        log_entries = tracker.logs(conn, iid) if row else []
        sessions = tracker.sessions_for(conn, iid) if row else []
        files = tracker.files_for(conn, iid) if row else []
        recv_kind, sent_by, waiting = _recv_of(conn, row) if row else ("", "", False)      # 남이 화면 보내기·마킹으로 보냈다(이슈 #20110·#20442)
        minfo = tracker.merge_of(conn, iid) if row else None
        _press = queued_press(conn, row)
        # 팀 이슈의 서버에 간 기록은 지우기·고치기가 거절된다(이슈 #2294 판 C 3.3) — 그 단추를 그리지 않는다.
        # 렌더는 연결이 닫힌 뒤라 번호대를 여기서 한 번 읽어 둔다.
        lock = tracker.team_lock_check(conn, iid)
        projs = tracker.project_list(conn) if row else []
        linked = tracker.projects_of_issue(conn, iid) if row else []
        linked_ms = tracker.milestones_of_issue(conn, iid) if row else []
        ms_pool = tracker.milestones_for_issue_form(conn, iid) if row else []
        # 계보 카드 행 — 사슬 상태(`chain_state.build`)와 같은 구성원(#1955). 조각·일반 대화 상세만 제 행부터 건다(둘은
        # 사슬 구성원이 아니라 `members` 가 빼지만, 제 화면에서는 제 자리를 보여야 한다).
        chain = ((tracker.chain_of(conn, iid) if row.get("kind") in tracker.HIDDEN_KINDS else chain_state.members(conn, iid))
                 if row else [])
        # 계보 카드의 사슬 상태 줄(이슈 #1947) — 한 번만 판정한다. 판정이 터져도 카드 하나가 화면을 죽이면 안 되니
        # 한 줄 남기고 상태 줄만 뺀다(`state=None` 은 종전 카드).
        chain_st, chain_err, chain_raw, chain_known, chain_left_at = None, "", {}, set(), {}
        if row:
            try:
                chain_st = chain_state.build(conn, iid, work=True)   # 일 층(이슈 #20134 판 B) — 상세만 켠다
            except Exception as e:  # noqa: BLE001
                # 상태 블록 자리에 실패 상자를 세운다(#1964 판단 23) — 구성원 줄과 접이는 그대로다
                chain_st, chain_err = None, _exc_line(e)
                print(f"[issues] 사슬 상태 판정 실패(#{iid}): {chain_err}", file=sys.stderr, flush=True)
            if chain_st is not None:
                # 보조 둘은 판정과 따로 접는다 — 하나가 터져도 멀쩡한 판정을 실패 상자로 바꾸지 않는다(#1964 리뷰)
                try:
                    chain_raw = chain_raw_lines(conn, chain_st)       # 「기록 원문」 원래 줄(#1964 판단 12)
                except Exception as e:  # noqa: BLE001
                    print(f"[issues] 기록 원문 찾기 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
                try:
                    chain_known = chain_known_deps(conn, chain_st)    # 다시 줄 선행 링크(판단 2)
                except Exception as e:  # noqa: BLE001
                    print(f"[issues] 선행 링크 확인 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
                try:
                    chain_mark_asks(conn, chain_st)                   # 요청의 「결정에 답하기」는 요청 카드로(이슈 #20494 판 3)
                except Exception as e:  # noqa: BLE001
                    print(f"[issues] 요청 링크 확인 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
                try:
                    chain_left_at = _left_made(conn, chain_st)        # 남겨 둔 것 줄의 「MM-DD 등록」(이슈 #20134 판단 19)
                except Exception as e:  # noqa: BLE001
                    print(f"[issues] 남겨 둔 것 등록일 읽기 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
        pcands = tracker.parent_candidates(conn, iid) if row else []
        deps = tracker.deps_of(conn, iid) if row else []
        dep_cands = tracker.dep_candidates(conn, iid) if row else []
        # 「안 함」 제안 카드의 닫기를 막는 이슈 — 조정 이슈와 그 하위(이슈 #20619)
        coord_kept = bool(row) and row["owner_hint"] == "drop" and (coord.is_coord(row) or coord.parent_coord(conn, iid, row) is not None)
        launch_dflt = driver.launch_settings(conn) if row else None
        # 결정 바로 답하기 스크립트(이슈 #1326)는 결정이 한 번이라도 있던 이슈에만 싣는다 — 다 답한 뒤에도
        # 「제안대로 n건 보내기」 결과 줄을 세워야 해서 열린 결정 수로 가르지 않는다.
        last_dec, open_dec = conn.execute("SELECT MAX(id), SUM(state='open') FROM issue_decision WHERE issue_id=?", (iid,)).fetchone() if row else (None, 0)
        has_decisions = last_dec is not None
        # 요약설명(이슈 #552) — 이력과 낡음 판정 재료를 같은 conn 에서 읽는다.
        summary_rows = tracker.summaries_for(conn, iid) if row else []
        # 「이 판의 문서」 칸(이슈 #1331) 재료 — 결과 리포트(#1297), 등록분 커밋, 머지 큐 입구의 요청.
        reports = tracker.reports_for(conn, iid) if row else []
        rep_facts = issue_face.report_facts(conn, iid, reports) if row else {}     # 리포트 행의 확인 수·내 할 일(이슈 #20621 결정 17)
        recorded = tracker.commits_for(conn, iid) if row else []
        merge_reqs = tracker.merge_reqs_for(conn, iid) if row else []
        # 이 쪽을 열기 전 열람 시각 — 접힌 이전 리포트의 「안 본 것 N」이 견준다(이슈 #2309). 열람은 콘솔이 응답을 만든 뒤에 적는다(B5).
        import next_action              # 늦은 import — next_action 이 흐름 화면 모듈을 끌고 온다
        viewer = next_action.reader(conn)
        seen = tracker.seen_get(conn, iid, viewer) if row and viewer is not None else None
        # 스냅샷은 낡음 판정(done 행)에만 쓰인다 — 요약이 없는 이슈(대다수)에서
        # 상세를 열 때마다 전 기록 조회가 헛돌지 않게 done 행이 있을 때만 잰다.
        summary_snap = (issue_summary.snapshot(conn, iid)
                        if row and any(r["state"] == "done" for r in summary_rows)
                        else None)
        # 화면 입구(이슈 #715) — 이 이슈가 어느 브랜치인지는 conn 이 열린 동안
        # 묻는다(렌더는 conn 이 닫힌 뒤다). 워크트리 조회(git)는 화면 한 장에 한
        # 벌(`links.Probe`) — 브랜치 찾기(폴더 근거)와 바로가기 묶음이 같이 쓴다.
        probe = links.Probe()
        branch_of = links.branch_of_issue(conn, iid, probe=probe) if row else None
        # 팀 콘솔로 옮긴 안내 행·옮겨 오지 않은 부모(이슈 #1165 A10) — 대응표가 없는 DB 는 둘 다 None 이다.
        moved_url = migrate.sealed_link(conn, iid) if row else None
        left_parent = migrate.unmoved_parent(conn, row) if row else None
        # 팀으로 올리기(이슈 #2294 판 C 3.6) — 올라갈 차례 머리 줄과 「팀으로 올리기」 카드의 재료. 합류하지 않은 콘솔은 None.
        team_up = _team_up_data(conn, iid) if row and not moved_url else None
        # 팀원 요청(이슈 #20494 판 2 Task 6) — 요청이면 화면 첫머리에 요청 카드 자리를 둔다(카드는 조각이 서버를 읽어 그린다).
        ask_issue = bool(row) and tracker.is_ask(conn, iid)
        # 팀·개인 표지와 팀 담당 칸(이슈 #2294 판 C 3.9) — 합류하지 않은 콘솔은 None(표지도 칸도 없다).
        team_side = _team_side(conn, row) if row else None
        # 머지 진행 띠(이슈 #1328 결정 3) — 머리 카드 브랜치 줄 아래. 요청이 없어도 빈 자리는 선다(30초마다 새 요청을
        # 보고 생기면 띠를 끼운다, `web/merge_band.js`). 못 읽어도 「머지 진행을 못 읽었다」 띠 하나로 접힌다.
        merge_slot = merge_band.issue_slot(conn, iid, place="head", token=token) if row else ""
        # 요건 카드(이슈 #1556) — 요건·달린 이슈·지정 제안의 재료. 열린 요건 목록은 변경 칸과 계보 카드 입구의 제안 목록이다
        req_data = requirement.card_data(conn, iid) if row else None
        around_entry = bool(row) and _around_entry(conn, row)       # 관계 칸의 「그림으로 보기」(이슈 #20806)
        req_open = (requirement.open_requirements(conn)
                    if row and (req_data is None or req_data["kind"] != "requirement") else [])
    finally:
        conn.close()
    if row is None:
        return 404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues")
    proj_line = ""
    if linked:
        proj_links = " · ".join(
            f'<a href="{ui.base()}/projects/{ui.esc(p["key"])}">{ui.esc(p["name"])}</a>'
            # 브랜치 병기(이슈 #124 1항) — 이슈에서 바로 "어느 브랜치인지".
            + (f' ⎇ {ui.esc(p["branch"])}' if p.get("branch") else "")
            for p in linked)
        proj_line = f'<p class="meta">프로젝트 {proj_links}</p>'
    ms_line = ""
    if linked_ms:
        ms_line = ('<p class="meta">일정 ' + " · ".join(
            f'◆ {ui.esc(m["label"])} {ui.esc(m["due"])}'
            f'{projects._dday_pill(m["due"])}' for m in linked_ms) + '</p>')
    next_btn = ""
    if row["state"] in ("open", "doing"):
        # [다음으로](이슈 #35) — 전역 rank 최상위. done·hold 는 「다음」 도출이
        # 건너뛰는 상태라 버튼도 안 낸다(`tracker.make_next` 도 거절한다).
        next_btn = (f'<form class="id-mnext" action="{ui.base()}/issues/{row["id"]}/next" method="post">'
                    f'{ui.hidden("token", token)}{ui.hidden("back", back)}'
                    f'<button type="submit" class="btn ghost sm"'
                    + ui.tip("전역 순서 맨 앞으로 올린다 — 일정이 이 이슈를 다음 차례로 잡는다")
                    + f'>{ui.icon("skip_next")} 다음으로</button></form>')
    done_btn, field_warn = head_done(row, token, back)
    # PIN 토글(이슈 #70 8항) — [다음으로]와 달리 상태 무관이라 항상 낸다.
    # 미루는 중이지만 까먹으면 안 되는 이슈가 대상이라, done·hold 도 꽂힌다.
    pinned = bool(row.get("pinned"))
    pin_btn = (f'<form action="{ui.base()}/issues/{row["id"]}/pin" method="post" '
               'style="display:inline">'
               f'{ui.hidden("token", token)}{ui.hidden("back", back)}'
               f'<button type="submit" class="btn sm icon{"" if pinned else " ghost"}" data-pc data-pact="id-pin"'
               f' data-on="{1 if pinned else 0}" aria-label="{PIN_NAME}" aria-pressed="{"true" if pinned else "false"}"'
               + ui.tip(PIN_TIP_ON if pinned else PIN_TIP_OFF)
               + f'>{ui.icon("push_pin", fill=pinned)}</button></form>')
    # 유지보수 표기(이슈 #189 5항)는 꼬리 줄이 글로 말한다. 기술지원 등록이 끝나 URL 이 붙었으면 ⋯ 안에 바로가기 줄도
    # 낸다(저장 게이트가 https?:// 만 통과시키므로 href 로 안전).
    # 「이 이슈에서 지금 할 일」 머리 한 줄(이슈 #1327 결정 2·14~17, B12) — 옛 「결정 N」 알약(이슈 #404)이 하던 일을
    # 동작까지 붙여서 한다(결정 15). 이 쪽의 열람은 콘솔이 응답을 만든 **뒤에** 적으므로(B5) 착지한 이 화면에는 안 본
    # 리포트가 그대로 선다. 한 줄 하나가 터져도 상세는 선다.
    # 이슈 #1487 — 같은 머리 줄이 「띄울 차례」·산 세션 상태(등록부)·경고 줄을 그린다. 「옵션 바꿔 띄우기」 접이는 띄울
    # 차례면(`fold_out`) 그 바로 아래(줄 밖, 머리 카드 안)에, 아니면 ⋯ 안에 선다. 등록부는 한 번 읽어 머리 줄과 세션 칸 알약이 같이 쓴다(결정 21).
    reg = _registry_once()
    cell_reg = reg[0]
    lfold, fold_out, repo_note, repo, judged = "", False, "", None, []
    watch = None                        # 이 일 지켜보기(이슈 #20791) — 단추가 안 서는 이슈는 None
    lost_box = ""                       # 끊긴 PC 의 이슈면 앞일과 「기다린다」·「옮긴다」(이슈 #20676)
    said = set()                        # 머리 줄이 이름을 댄 이슈 번호 — 관계 칸이 되풀이하지 않는다(이슈 #20621 답 15)
    try:
        import next_view                # 늦은 import — next_view 가 이 모듈을 import 한다
        lconn = tracker.connect()
        try:
            cell_reg = with_perm_asks(lconn, cell_reg)
            repo, judged = repo_facts(lconn, row, reg[0])
            repo_note = repo_pick.moved_note(lconn, iid, repoed, repoed_kind, token) if repoed_kind else ""
            lost_box = pclost_view.detail(lconn, token, iid, time.time())
            next_line, lfold, fold_out = next_view.render_head_for(lconn, iid, token=token, look=look, fresh=fresh,
                                                                   registry=reg, probe=probe, repo=repo, said=said)
            watch = livewatch_view.parts(lconn, iid, probe)
        finally:
            lconn.close()
    except Exception as e:  # noqa: BLE001
        next_line = ('<div class="nx-line none" id="launch" tabindex="-1" role="status" data-rk-part="line"><p class="what">'
                     + ui.esc(f"지금 할 일을 읽지 못했다 — {type(e).__name__}") + '</p><div class="go"></div></div>')
    # 두 면 전환(이슈 #2245) — 머리 줄에 정보·대화 링크, 대화 쪽에 탭 상태 한 칸(`talkview.tab_state`, 기본 받는 세션의 지금
    # 줄 종류). 등록부는 위에서 한 번 읽은 것을 그대로 넘긴다(못 읽었으면 None). 30초마다 바꾸는 일은
    # `web/facetab.js`. 탭 상태 하나가 터져도 상세는 선다 — 칸만 비운다.
    import talkview                     # 늦은 import — talkview 가 issues 를 함수 안에서 부른다
    tab = ""
    try:
        tconn = tracker.connect()
        try:
            tab = talkview.tab_state(tconn, row["id"], registry=reg[0], agents=agents)
        finally:
            tconn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 대화 탭 상태 읽기 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
    faces = talkview.faces_nav(row["id"], sessions, agents, current="info", tab=tab, state=True)
    support_line = ""
    if row.get("support_url"):
        support_line = (f'<p class="meta">기술지원 등록 건 '
                        f'<a href="{ui.addr(ui.esc(row["support_url"]))}" '
                        f'target="_blank" rel="noopener">'
                        f'{ui.esc(row["support_url"])}</a></p>')
    # 분량 메타 줄(이슈 #115 D3) — size(시간)·sessions(판 수) 두 축과 어긋남
    # 배지. 배지는 감사·조사형(시간은 짧은데 판이 많은) 이슈의 표식이다.
    plan_line = ""
    if row.get("size") or row.get("sessions"):
        bits = []
        if row.get("size"):
            bits.append(f'크기 {row["size"]}'
                        f'({tracker.SIZE_LABEL.get(row["size"], "?")})')
        if row.get("sessions"):
            bits.append(f'판수 {row["sessions"]}')
        # 아이콘 없이 호박 알약 글만 둔다(이슈 #1970) — 상세 안에서 `warning` 은 계보 카드의 「끊김」 하나다(#1964 판단 30).
        mism = (ui.pill("warn", f'{row["size"]}인데 {row["sessions"]}판')
                if tracker.size_sessions_mismatch(row.get("size"),
                                                  row.get("sessions")) else "")
        plan_line = f'<p class="meta">분량 {" · ".join(bits)}{mism}</p>'
    # 판에 정한 발사 옵션(이슈 #1400) — 정해 두면 자동 발사 길이 조상 발사분 대신 이 값으로 띄운다. 편집 폼의
    # 「다음 발사」 두 칸이 고치는 자리다. 「분량」 줄에 붙여 메타 줄 하나로 둔다(새 카드 금지).
    _preset = tracker.launch_preset_label(row)
    if _press:
        _opts = [_press["opts"][k] for k in ("model", "effort") if _press["opts"][k] not in ("", "-")]
        plan_line += f'<p class="meta">다음 발사 {ui.esc("·".join(_opts) or "기본 모델")} (줄에 세울 때 고름)</p>'
    elif _preset:
        plan_line += f'<p class="meta">다음 발사 {ui.esc(_preset)} (판에 정함)</p>'
    # 브랜치 입구 줄(이슈 #715 → #1119) — 이 이슈의 브랜치를 바로가기 셋(코드 · code-server
    # · 관전, `links.branch_entries`)으로 잇는다. **새 카드를 만들지 않는다**(「관련」 묶음
    # 카드 금지, ESQD-141) — 머리 ⋯ 안의 메타 줄 하나로 붙고, 항목이 없으면 줄도 없다.
    # 브랜치 이름을 함께 적는 이유: 머지 요청이 여럿이면 링크는 **가장 최근** 것을 가리킨다.
    # 머지된 요청은 「코드」가 범위 diff(빈 화면) 대신 머지 커밋으로 간다 — 묶음이 정한다.
    branch_line = ""
    if branch_of:
        entries = links.shortcuts(branch_of, probe)
        if entries:
            branch_line = (f'<p class="meta">브랜치 {ui.esc(branch_of.branch)} · '
                           + " · ".join(
                               f'<a href="{ui.addr(ui.esc(href))}"{links.new_tab(label)}>'
                               f'{ui.icon(ic)} {ui.esc(label)}</a>'
                               for label, href, ic in entries) + '</p>')
    # `wrap`(#760 G2-18) — 상세 머리 제목만 줄바꿈한다. 이 화면이 그 이슈가
    # 무엇인지 말하는 자리인데 한 줄 말줄임이면 폰에서 제목 절반이 잘렸다.
    # 목록 카드 머리(`.card-title`)는 그대로 한 줄이다.
    # 편집은 본문 카드의 토글 체크박스를 가리키는 label 이라 JS 가 없다.
    # 옮긴 안내 행(spec 4.4) — 머리 카드보다 위에 팀 콘솔의 같은 번호로 가는 링크 하나. 여기 본문과 기록은
    # 되돌릴 때의 원본이라 지우지 않는다. 주소는 seal 이 http(s) 꼴을 재고 적은 값이다.
    moved_note = ""
    promoted_to = re.fullmatch(r"/issues/(\d+)", moved_url or "")
    if promoted_to:
        # 팀으로 올린 안내 행(이슈 #2294 판 C 3.6, `migrate.seal_one`) — 이 콘솔 안의 새 팀 번호로 간다(새 창 아님).
        moved_note = ('<div class="card moved-note"><div class="card-head">'
                      f'<span class="card-title">{ui.icon("upload")} 팀 이슈로 올림</span>'
                      f'{ui.pill("idle", "안내 행")}</div>'
                      '<p class="meta">이 이슈는 '
                      f'<a href="{ui.addr(ui.esc(moved_url))}">팀 이슈 #{int(promoted_to.group(1))}</a> 으로 올렸다 — '
                      '여기 기록은 옛 번호에 그대로 남는다.</p></div>')
    elif moved_url:
        moved_note = ('<div class="card moved-note"><div class="card-head">'
                      f'<span class="card-title">{ui.icon("open_in_new")} 팀 콘솔로 옮김</span>'
                      f'{ui.pill("idle", "안내 행")}</div>'
                      '<p class="meta">이 이슈는 팀 콘솔의 같은 번호에서 이어 간다 — '
                      f'<a href="{ui.addr(ui.esc(moved_url))}" target="_blank" rel="noopener">{ui.esc(moved_url)}</a>'
                      '</p></div>')
    pending_note, promote_card = _team_up_html(token, row["id"], back, team_up)
    # 팀 콘솔에서 부모가 개인 콘솔에 남은 번호(spec 4.1 표) — 없는 곳으로 가는 링크 대신 글로 둔다.
    parent_line = (f'<p class="meta">부모 개인 콘솔 #{int(left_parent)}(옮기지 않음)</p>'
                   if left_parent else "")
    # 아이콘만(단추 규칙 #20278 어긋남 40) — 이름은 aria-label, 툴팁 끝 글쇠 `e` 는 키 표 acts(`.id-head label[for^="edittog"]`)가 단다.
    # 토글 라벨이라 Tab 길은 짝 체크 칸(`input.edittog`)이 서고, `;` 표지는 `label.btn` 이 받는다 — 둘 다 옛 글자 꼴 그대로다
    edit_btn = (f'<label class="btn ghost sm icon" for="edittog{row["id"]}" data-pc data-pact="id-edit" aria-label="{EDIT_NAME}"'
                + ui.tip(EDIT_TIP)
                + f'>{ui.icon("edit")}</label>')
    # 본문과 편집은 **한 카드**다(이슈 #68 4항). 예전엔 읽기 카드가 위,
    # 편집 접기가 리포트·계보 카드 뒤에 따로 있어 한 줄 고치는 데 화면 두
    # 판을 지나야 했다. 두 pane 을 토글로 갈라 두면 제목·본문이 두 번 나오는
    # 일(이슈 #25 6항이 편집을 접어 둔 이유)도 그대로 막힌다.
    # 한 칸 배치(내용 폭 959px 이하)는 본문 세 줄과 「본문 모두 보기」다(이슈 #2309·#20621, 꼴은 `web/idhead.css`) — 체크 칸이 글과 라벨보다 **앞**이라야 CSS 의 `~` 가 닿는다.
    # `autocomplete=off` 는 브라우저가 새로 고칠 때 옛 체크를 되살려 탭 기억(`data-keep-tab`)과 다투지 않게 한다.
    # 받은 요청(이슈 #20110)은 카드가 본문을 쓰인 그대로 다 보인다 — 접으면 띄우기 전에 못 본 글이 세션에 간다.
    if waiting:
        body_html = ""
    elif row["body"]:
        text = issuesec.body_html(row)
        if secretary_ledger.is_secretary(row):
            text = secretary_ledger.anchored(text)
        body_html = (f'<input type="checkbox" class="bodytog" id="bodytog{row["id"]}" data-keep-tab="body" data-fresh-ignore '
                     'autocomplete="off" aria-label="본문 모두 보기">'
                     f'<div class="id-clip">{text}</div>'
                     f'<label class="bodylbl" for="bodytog{row["id"]}"><span class="more">{ui.icon("expand_more")} 본문 모두 보기</span>'
                     f'<span class="less">{ui.icon("expand_less")} 본문 접기</span></label>')
    else:
        body_html = ui.empty("본문이 없다 — 편집으로 채운다")
    # 머리에 편집을 둔다(이슈 #20621 결정 14) — 기록 아래로 내려간 긴 본문의 끝이 아니라 첫 줄에서 고친다.
    # 고친 때를 따로 적어 두지 않아, 편집으로 바뀐 본문도 「등록할 때 쓴 글」이다
    body_head = ('<div class="card-head bodyhead"><span class="card-title">본문</span>'
                 f'<span class="ctail">{ui.esc(ui.fmt_dt(row["created"]))} 등록할 때 쓴 글</span>'
                 f'<label class="btn sm ghost" for="edittog{row["id"]}"'
                 + ui.tip("제목·본문과 분류·날짜·연결을 이 자리에서 고친다")
                 + f'>{ui.icon("edit")} 편집</label></div>')
    view_pane = ('<div class="pane view">' + body_head
                 + (_sent_card(row, sent_by, waiting, files, log_entries, sessions) if recv_kind == "screen"
                    else _mark_card(row, sent_by, waiting, files, log_entries, sessions) if recv_kind else "") + body_html + '</div>')
    req_opts = "".join(f'<option value="{ui.esc(n)}">' for n in req_names)
    # 편집 폼은 접어 둔다(이슈 #25 6항) — 펴 두면 제목·본문이 화면에 두 번
    # (읽기 카드 + 입력칸) 나와 폰에서 페이지가 두 배로 길어졌다. `<details>`
    # 는 JS 없이 접히고, 열린 상태는 브라우저가 유지하지 않으므로 저장 후
    # 302 로 돌아오면 다시 접힌다 — 그게 기본 화면이 짧아야 하는 이 카드의
    # 의도와 맞는다.
    # 편집 폼은 라벨 + 2열이다(이슈 #70 5항). 종전엔 select·input 이 라벨
    # 없이 세로로만 쌓여, 어느 칸이 무슨 값인지 값을 보고 역산해야 했고
    # 폼이 화면 두 판을 먹었다. 라벨(.flabel)이 설명용 meta 두 줄을 대체한다.
    form = ('<div class="pane edit">'
            f'<form action="{ui.base()}/issues/{row["id"]}" method="post" data-draft="issue-edit:{int(row["id"])}">'
            + ui.hidden("token", token) + ui.hidden("back", back)
            + _fld("제목",
                   f'<input type="text" name="title" '
                   f'value="{ui.esc(row["title"])}">')
            + _fld("본문(markdown)",
                   '<textarea name="body" rows="8">'
                   f'{ui.esc(row["body"])}</textarea>')
            + _frow(_fld("상태",
                         _select("state", [(s, tracker.STATE_LABEL[s])
                                           for s in tracker.STATES],
                                 row["state"])),
                    _fld("우선순위",
                         _select("prio", [(p, tracker.PRIO_LABEL[p])
                                          for p in tracker.PRIOS],
                                 row["prio"])))
            + _frow(_fld("부류",
                         _select("kind", _kind_opts(row["kind"]), row["kind"])),
                    _fld("소요 규모",
                         # ''("미지정")은 **아직 판정 안 된 행에만** 보인다
                         # (이슈 #703 재검토, 독립 리뷰 2회). 값이 있는 행에서
                         # 빈 값을 고를 수 있으면 판정을 지우는 길이 되고
                         # (라운드 2 가 막은 것), 값이 없는 행에서 빈 옵션이
                         # 없으면 handle_update 가 폼을 통째로 다시 제출할 때
                         # 폼이 사용자 대신 M 을 골라 버린다(라운드 2 가 새로
                         # 낸 것 — size=None 행을 열어 제목만 고쳐도 select
                         # 가 'M' 을 보여주고 그 값이 그대로 저장됐다). 이
                         # 조건이 둘을 함께 잡는다: 비어 있으면 미지정이 뜨고
                         # 고르지 않으면 tracker.update 의 no-op 가드가 NULL
                         # 을 지킨다.
                         _select("size",
                                 ([("", "미지정")] if not row["size"] else [])
                                 + [(s, tracker.SIZE_LABEL[s])
                                    for s in tracker.SIZES],
                                 row["size"] or "")))
            # 처리 주체(이슈 #200) — 확정은 여기서도 고칠 수 있다. 빈 값
            # 저장은 update() 계약대로 owner_hint 를 안 건드린다.
            + _frow(_fld("처리 주체",
                         _select("owner", [(o, w) for o, w in tracker.owner_labels().items() if o in tracker.OWNERS],
                                 row["owner"])))
            # 판에 정한 발사 옵션(이슈 #1400) — 자동 발사(머지·push·결정 재개, 닫기 다음 판, 인계 후속)가 조상
            # 발사분보다 먼저 쓴다. 머리 줄 한 번 누름도 같다(`manual_launch_opts`). 「옵션 바꿔 띄우기」 접이에서
            # 고친 값은 그 자리 선택이 이긴다. 「정하지 않음」 = 빈 값(지움).
            # 조정 이슈에는 칸을 안 낸다 — 조정자 호출(`_coord_launch`)은 판에 정한 값을 안 쓴다. 칸이 없으면 표식도
            # 없어 저장이 값을 안 건드린다.
            + ("" if coord.is_coord(row) else
               ui.hidden(PRESET_FORM_MARK, "1")
               + _frow(_fld("다음 발사 모델",
                            _select("launch_model", [("", "정하지 않음")]
                                    + _preset_options(driver.model_names(), driver.model_usable, row.get("launch_model"), "모델"),
                                    row.get("launch_model") or "", ' data-mp-model="preset" data-mp-use="session"', grouped=True)),
                       _fld("다음 발사 effort",
                            _select("launch_effort", [("", "정하지 않음")]
                                    + _preset_options(driver.effort_names(), driver.effort_ok, row.get("launch_effort"), "effort"),
                                    row.get("launch_effort") or "", ' data-mp-effort="preset" data-mp-use="session"')))
               + (_mode_field(row) if launchmode.takes_mode(row) else ""))
            # 예상 판수(이슈 #115 D3) — 판 짜기 산출이 채우지만 사람이 여기서
            # 고칠 수 있다. 빈 값 = 미산출(NULL).
            + _frow(_fld("예상 판수",
                         f'<input type="text" name="sessions" '
                         f'inputmode="numeric" pattern="[0-9]*" '
                         f'value="{ui.esc(str(row["sessions"] or ""))}" '
                         f'placeholder="판 수(양의 정수, 빈 값=미산출)">'))
            + _frow(_fld("마감",
                         f'<input type="date" name="due" '
                         f'value="{ui.esc(row["due"] or "")}">'),
                    _fld("약속일",
                         f'<input type="date" name="promised" '
                         f'value="{ui.esc(row["promised"] or "")}">'))
            + _frow(_fld("오늘로 올리기",
                         f'<input type="date" name="today_on" '
                         f'value="{ui.esc(row["today_on"] or "")}">'),
                    _fld("전달 채널",
                         _select("channel",
                                 [(c, tracker.CHANNEL_LABEL.get(c, c))
                                  for c in tracker.CHANNELS],
                                 row["channel"])))
            + _frow(_fld("요청자",
                         f'<input type="text" name="requester" '
                         f'value="{ui.esc(row["requester"])}" list="req-names" '
                         f'placeholder="요청자">'
                         f'<datalist id="req-names">{req_opts}</datalist>'),
                    _fld("태그(콤마)",
                         # 저장소를 고르면 그 자리에서 다시 그린다 — 옛 태그열이 남으면 이 폼의 저장이 고르기 전으로 되돌린다(#20028)
                         f'<input type="text" name="tags" data-rk-part="edit-tags" '
                         f'value="{ui.esc(row["tags"])}" '
                         f'placeholder="태그(콤마)">'))
            # 유지보수 표기(이슈 #189 5항) — 기술지원시스템(support_reg) 등록
            # 대상 식별 + 등록 후 그 건의 바로가기. URL 은 https?:// 만
            # 저장된다(tracker.SUPPORT_URL_RE).
            + _frow(_fld("유지보수",
                         _select("maint", [("0", "일반"), ("1", "유지보수")],
                                 str(row.get("maint") or 0))),
                    _fld("기술지원 등록 건 URL",
                         f'<input type="url" name="support_url" '
                         f'value="{ui.esc(row.get("support_url") or "")}" '
                         f'placeholder="https://… (등록 후 바로가기)">'))
            # 프로젝트는 체크박스 다중지정(2026-08-14 사용자 요건 — 폰에서
            # multi-select 보다 낫다). done 프로젝트도 포함한다 — 지금 연결된
            # 프로젝트가 종결이어도 보기에서 빠지면 저장이 조용히 연결을 끊는다.
            + _project_checks(projs, {p["id"] for p in linked})
            # 설정에서 프로젝트를 고치면 고를 일정이 달라진다 — 그 자리에서 다시 그린다(web/idvals.js)
            + f'<div data-rk-part="edit-ms">{_milestone_checks(ms_pool, {m["id"] for m in linked_ms})}</div>'
            # 저장 뒤 어디로 갈지는 **누른 버튼**이 정한다(이슈 #64 1항).
            # 목록으로 튕겨 나가는 한 갈래만 있던 탓에, 한 이슈를 두세 번
            # 고칠 때마다 목록에서 그 이슈를 다시 찾아 들어와야 했다.
            # name=stay 는 **누른 버튼만** 전송된다(HTML submit 규칙) —
            # hidden 필드나 JS 없이 두 갈래가 갈린다.
            + '<div class="btns end">'
              '<button type="submit" class="btn sm">저장하고 목록으로</button>'
              '<button type="submit" name="stay" value="1" class="btn sm ghost">'
              '저장하고 계속</button></div></form>'
            # 닫는 길(독립 리뷰 I5) — 옛 <details> 는 summary 를 다시 눌러
            # 접혔다. 토글로 바꾸면서 그 길이 사라져, 고친 결과를 렌더된 본문
            # 으로 보려면 목록에 나갔다 다시 들어와야 했다('저장하고 계속'은
            # ?edit=1 로 돌아오므로 새로고침해도 편집 상태다).
            + '<div class="btns end">'
            + f'<label class="btn sm ghost" for="edittog{row["id"]}"'
            + ui.tip("고치기를 멈추고 렌더된 본문으로 돌아간다 — 저장은 위 버튼")
            + f'>{ui.icon("visibility")} 읽기로</label></div>'
            # 팀 이슈는 지우지 않는다(이슈 #2294 판 C 3.3) — 삭제 폼을 그리지 않는다
            + ("" if lock() else (
                f'<form action="{ui.base()}/issues/{row["id"]}/delete" method="post" '
                'onsubmit="return confirm(\'이 이슈를 지울까요? '
                '되돌릴 수 없습니다\')">'
                + ui.hidden("token", token) + ui.hidden("back", back)
                + '<div class="btns end"><button type="submit" class="btn sm danger"'
                + ui.tip("이 이슈와 그 결정 로그·리포트를 지운다 — 되돌릴 수 없다")
                + f'>{ui.icon("delete")} 삭제</button></div></form>'))
            + '</div>')
    # 체크박스가 두 pane 보다 **앞**이어야 CSS 의 `~` 가 닿는다.
    body_card = (f'<div class="card bodycard">'
                 f'<input type="checkbox" class="edittog" '
                 f'id="edittog{row["id"]}"{" checked" if edit else ""}>'
                 + view_pane + form + '<!--/bodycard--></div>')
    # 댓글·결정 로그(이슈 #142 3항) — 별도 댓글 기능을 만들지 않고 이 카드가
    # 겸한다: 둘 다 '이슈에 붙는 시각 달린 한 마디'이고, 세션 프롬프트 주입·
    # 미응답 결정 판정(unanswered_decisions)이 이미 이 표를 본다. 표가 둘이면
    # 사람 응답이 어느 쪽에 적혔는지에 따라 결정 판정이 갈린다.
    detail_url = detail_loc(row["id"], back)
    # 요약설명 접이(이슈 #552) — 머리의 ⋯ 안이다(이슈 #2309). 새로고침 링크가
    # back 을 실은 상세 URL 을 써야 해서 detail_url 뒤에 만든다.
    summary_fold = issue_summary.render_card(token, row["id"], back, detail_url,
                                             summary_rows, summary_snap)
    # 시간순 기록(이슈 #1081, 계획서 #1055 §5.3) — 회차·리포트·커밋 카드와 댓글·결정 로그 목록이 한 줄기로
    # 접혔다. 로그 행 모양(고치기 폼, 출처, 머리표)은 여기 `_log_row` 가 진다.
    log_by_id = {e["id"]: e for e in log_entries}
    rounds = {(s["bg_id"] or (s["claude_sid"] or "")[:8]): n for n, s in enumerate(sorted(sessions, key=lambda s: (s["created"], s["id"])), 1)}
    rounds.pop("", None)

    def log_item(e):
        return _log_row(token, row["id"], back, detail_url, e, editlog, locked=lock("issue_log", e["id"]), rounds=rounds)

    def dec_log(lid):
        e = log_by_id.get(lid)
        return (_log_body(e, detail_url, locked=lock("issue_log", lid), word=True)
                if e is not None and lid != editlog else "")
    # 결정 카드(이슈 #404 Task 8) — 본문 열의 **맨 앞 읽을 칸**(리포트보다 앞, 이슈 #20621 결정 14). 결정은 답을
    # 기다리는 것이고 리포트·로그는 읽는 것이라, 답할 것이 먼저 보여야 한다.
    dec_card = decision_card(token, row["id"], back)
    # 작성칸(이슈 #1080)은 기록 머리 바로 아래의 접이 「기록 쓰기」다(이슈 #20621 결정 10) — 새것이 위라 쓰는 칸도 위다. 댓글·결정 기록 /
    # 후속 등록 탭 둘, 기록이 기본. 세션이 있으면 글 칸 아래 「대화 열기」(이슈 #2245 — 세션에 보내기는 대화 면이 맡는다).
    found, found_note = commits.discover(row["id"])     # 화면 한 장에 한 번 — 타임라인과 문서 칸이 같이 쓴다
    src = _src_frag(row)                                # 화면 한 장에 한 번 — 타임라인과 머리의 ⋯ 가 같이 쓴다(온 곳이 파일을 읽는다)
    tl_html, n_records = timeline.section(token, row["id"], log_item=log_item, dec_log=dec_log, found=(found, found_note),
                                          src_frag=src, editlog=editlog, agents=agents,
                                          keep=(("back", "issue"), ("iback", back)))
    tl_sec = ('<section class="card isec tlsec" aria-label="기록" data-foldbox="tl">' + timeline.head(n_records)
              + _composer(token, row, back, talkview.talk_go(row["id"], sessions, agents))
              + tl_html + '</section>')
    # 머리(이슈 #2309 판단 1~3) — DOM 차례가 곧 보이는 차례다: 제목·면 전환·단추·⋯, 꼬리 줄, 지금 할 일, 접이(띄울 차례면),
    # 머지 띠. 나머지 정보 줄은 ⋯ 안이다. 꼬리 줄의 기록 수가 타임라인 셈이라 여기서 짓는다.
    work = _work_of(chain_st)
    start_line = f'<p class="meta">일 시작 {ui.esc(workspan.span_lines(work)["start"])}</p>' if work else ""
    metas = (f'<p class="meta">등록 {ui.ts(row["created"], both=True)} · 수정 {ui.ts(row["updated"], both=True)}{src}</p>'
             + start_line + plan_line + branch_line + proj_line + ms_line + support_line + parent_line + _usage_line(row["id"]))
    panels = _value_panels(token, row, team=team_side, projs=projs, linked=linked, repo=repo, judged=judged, rows=reg[0])
    acts = detail_acts(row["id"], pinned=pinned, go=next_view.go_act(next_line), done=bool(done_btn),
                       close=next_view.CLOSE_PACT in next_line, cu=bool(whos), watch=watch and watch[0])
    watch_btn, watch_row, watch_slot = "", "", ""
    if watch:
        watch_btn = livewatch_view.head_button(iid, token, on=watch[0], back=back)
        watch_row = livewatch_view.more_row(iid, token, on=watch[0], seated=any(a[0] == "watch" for a in acts), back=back)
        watch_slot = livewatch_view.slot(iid, watch[1])
    head = ('<div class="card id-head"><div class="id-hrow">'
            f'<span class="card-title wrap">'
            f'{ui.icon("push_pin", fill=True) + " " if pinned else ""}'
            f'#{row["id"]} {ui.esc(row["title"])}</span>{faces}'
            f'<span class="id-hacts" data-rk-part="acts">{done_btn}{edit_btn}{pin_btn}{watch_btn}</span>'
            + _head_more(fold="" if fold_out else lfold, summary=summary_fold, metas=metas, next_btn=next_btn,
                         asker=_asker_slot(token, row, back, team_side, chain=chain, work=work),
                         cu="" if whos is None else '<div class="id-mnext">' + customer_doors.pick_button(
                             "issue", row["id"], whos, cls="btn sm", pact="id-cu") + "</div>", watch=watch_row)
            + f'</div>{field_warn}'
            + _tail_row(row, word_html=_head_pill(chain_st, row), rounds=len(sessions), records=n_records, team=team_side,
                        last=max((e["at"] for e in log_entries), key=timeline.norm, default=""), linked=linked, projs=projs, repo=repo,
                        panels=panels, cu=customer_doors.head("issue", row["id"], whos, "id-cu"))
            + watch_slot
            + '<div class="iv-msg" role="alert" data-iv-msg hidden></div>'          # 못 바꾼 까닭 줄 — 다시 그리는 자리 밖
            + next_line + lost_box + f'<div data-rk-part="rc">{_recheck_line(row, token)}</div>' + (lfold if fold_out else "") + merge_slot + '</div>')
    # 제안 카드(이슈 #200) — 세션 카드 바로 위. hint 만 있고 owner 미정일 때만
    # 렌더(_propose_card 가 빈 문자열로 접는다).
    propose_card = _propose_card(token, row, back, why=_drop_why(log_entries), kept=coord_kept)
    # 채팅(이슈 #596) — google 플러그인의 조각(`issue.chat_card`, 판 G)이 `(HTML, 빈 이름)` 을 낸다. 전달분이나 구독이
    # 있으면(빈 이름이 빈 글) 카드가 세션 칸 뒤에 서고, 없으면 그 HTML 은 세션 칸 끝에 끼우는 한 줄이다(이슈 #20621 답 27).
    # 조각이 없으면(google 을 끈 설치) 둘 다 없다.
    chat_card = chat_line = ""
    for html, empty_name in plugin_registry.fragment_results("issue.chat_card", token=token, iid=row["id"]):
        if empty_name:
            chat_line += html
        else:
            chat_card += html
    sess_alert = (ui.alert("세션 상태를 못 물어봤다", agents_error, "뱃지가 없는 것이 '끝났다'가 아니다", act=ui.reread())
                  if agents_error else "")
    session_card = _session_launch_card(token, row, sessions, agents, back=back, dflt=launch_dflt, parts="list", reg=cell_reg,
                                        alert=sess_alert, extra=chat_line)
    # 관계 칸(이슈 #20621 결정 12) — 요건, 계보, 선행, 병합이 한 칸이다
    import issue_rel                    # 늦은 import — issue_rel 이 이 모듈의 줄 그리기를 쓴다
    rel_card = issue_rel.render(token, row, back, state=chain_st, raw=chain_raw, state_err=chain_err, known=chain_known, left_at=chain_left_at,
                                chain=chain, deps=deps, dep_cands=dep_cands, pcands=pcands, req=req_data, open_reqs=req_open, minfo=minfo,
                                locked=lock(), said=said, around=around_entry)
    # 붙이기는 됐는데 세션 이름만 못 고친 경우(이슈 #378) — 302 가 실은
    # `?renamed=0`. 화면 입구는 평문 꼬리를 못 보므로 여기서 말하지 않으면
    # 사람은 목록의 `#N` 이 왜 그대로인지 알 길이 없다. 다시 붙이면 이름
    # 고치기만 재시도된다(연결은 멱등).
    toast = (ui.toast("붙였다 — 세션 이름은 못 고쳤다(다시 붙이면 이름만 "
                      "재시도한다)") if renamed == 0 else "")
    toast += launched_toast(sessions, launched)
    rq_text = req_card.toast_text(row["id"], rq)
    toast += ui.toast(rq_text) if rq_text else ""
    # 첨부 칸(이슈 #70 4항) — 참고자료는 리포트(결과) 다음. 회차 카드 유무와
    # 무관하게 늘 그린다 — 첨부는 회차 소속이 아니라 이슈 전체의 참고자료라
    # 판정 화면(아래) 유무로 숨거나 나타나면 안 된다.
    upfail_box = ""
    if upfail:
        # 새 이슈 판의 JS 없는 길에서 첨부가 실패했다(이슈 #2344 판 3, 문항 7 끝) — 302 `?upfail=1#files` 로 와 첨부 칸 맨 위에
        # 「올리지 못한 파일 n개 — …」 알림을 세운다.
        import newissue          # 늦은 import — newissue 가 이 모듈을 싣는다
        upfail_box = newissue.upfail_alert(log_entries)
    file_card = issue_file_view.render_card(token, row["id"], files, lock=lock, alert=upfail_box)
    # 읽고 답하는 자리 넷(답할 결정, 리포트, 기록, 본문)과 옆 칸(관계, 첨부, 세션 목록, 담당 제안, 설정 블록 — 결정 11)이다.
    # DOM 차례는 폭과 상관없이 하나고 칸 수는 `web/idinfo.css` 가 내용 폭으로 고른다(이슈 #20621 결정 7). 넷은 비어도
    # 늘 그린다 — 칸에 놓는 규칙이 자리 수를 안 따지게. 남는 카드 넷과 답할 결정은 시각이 있는 사건이 아니거나
    # 답할 자리라 타임라인에 접지 않는다(계획서 §5.3).
    # 결과 리포트·문서 칸(이슈 #1331)은 답할 결정 바로 뒤다 — 결과 리포트 카드(#1297)를 흡수했다. 리포트는 타임라인
    # 사건만으로는 뒤에 사건이 몇 건 붙으면 「이전 기록」 접기에 묻혔고(#1290), 본문 아래에 두면 긴
    # 본문(#1316, 3589자)에서 첫 화면 밖이었다. 사이드가 아니라 본문 열인 이유: 한 칸 배치에서 사이드는 타임라인
    # 밑으로 내려간다. 발견 스캔(`commits.discover`)은 위 타임라인이 쓴 것을 그대로 쓴다.
    #
    # 본문 열의 차례는 답할 결정 → 리포트 → 기록 → 본문이다(이슈 #20621 결정 14). 본문은 등록할 때 쓴 글이고 기록이
    # 지금이라 기록이 앞에 선다. 둘만 본문이 앞이다 — 받은 요청은 본문 카드가 요청 그 자체고, 편집 중(`?edit=1`)이면
    # 폼이 기록 밑에 묻혀 저장 칸을 못 찾는다.
    docs, docs_note = issue_docs.collect(row["id"], recorded, found, found_note)
    docs_card = issue_docs.render_card(token, row["id"], reports, docs, docs_note, sessions, lock=lock, seen=seen, facts=rep_facts)
    # 「팀으로 올리기」는 저장소를 바꾸면 서거나 사라진다(#20028 결정 65) — 자리를 늘 두고 고른 뒤 다시 그린다
    # 정보 면에는 단계 카드를 두지 않는다 — 같은 단계를 목록 행과 동작 판이 보인다(#20283, 화면 마킹 #20282, 옛 카드는 #20145 판 2 작업 9)
    # 요청 카드는 맨 앞이다(설계서 7.1) — 폰에서는 이슈 화면 첫머리, 데스크톱에서도 본문보다 위다.
    ask = askcard.placeholder(row["id"], back) if ask_issue else ""
    log_part = f'<div class="ig-log">{tl_sec}</div>'
    body_part = f'<div class="ig-body">{body_card}</div>'
    main = (f'<div class="ig-top">{ask}<div data-rk-part="promote">{promote_card}</div>{dec_card}</div>'
            + f'<div class="ig-rep">{docs_card}</div>'
            + (body_part + log_part if waiting or edit else log_part + body_part)
            # 열린 결정이 하나도 없으면 남은 초안을 걷으라고 말한다 — 이 화면이 아는 마지막 결정까지만(이슈 #20683)
            + (f'<i hidden data-dec-none="{iid}" data-top="{last_dec}"></i>' if has_decisions and not open_dec else "")
            + (f'<script>{ui.DECSEND_JS}</script><script>{ui.DECIDE_JS}</script>' if has_decisions else "")
            # 리포트·첨부 행의 ⋯ — Esc 로 닫고 초점이 돌아온다(`window._rowmenu` 가 한 번만 돈다)
            + f'<script>{ui.ROWMENU_JS}</script>')
    side = (rel_card + file_card + session_card + chat_card + propose_card
            + _side_settings(token, row, back, projs, linked, team=team_side,
                             state_pill=(ui.pill("idle", _pending_word(chain_st, row)) if _pending_word(chain_st, row) else ""),
                             repo_row=_repo_row(token, repo, judged, dup="repo" in panels) if repo else "", panels=panels))
    return 200, ui.page("이슈",
                        f"<style>{ui.REPOPICK_CSS}{ui.IDHEAD_CSS}{ui.IDINFO_CSS}{ui.IDVALS_CSS}{ui.ASKCARD_CSS if ask_issue else ''}</style>" + band + moved_note + pending_note + _plain_note(row) + head + foreign
                        + (_repo_sheet(token, repo, judged) if repo else "")
                        # 펼친 것은 이 기기에 기억한다(이슈 #20681, web/foldall.js) — 스크립트가 칸 바로 뒤라 접힌 채 한 번 그려졌다 펴지지 않는다
                        + f'<div class="id-wrap" data-foldmem="issue/{int(row["id"])}"><div class="id-grid"><div class="id-main">{main}</div>'
                        + f'<aside class="id-side" aria-label="설정과 관계">{side}</aside></div></div><script>{ui.FOLDALL_JS}</script>'
                        + toast + repo_note + f"<script>{ui.SWIPE_JS}</script><script>{ui.NEXT_JS}</script>"
                        + f"<script>{ui.REPOPICK_JS}</script><script>{ui.IDHEAD_JS}</script><script>{ui.IDVALS_JS}</script><script>{ui.MERGE_BAND_JS}</script>"
                        + f"<script>{ui.LAUNCH_JS}</script><script>{ui.MODEWHY_JS}</script><script>{ui.DIAG_JS}</script><script>{ui.RESV_JS}</script><script>{ui.RECHECK_JS}</script>"
                        + f"<script>{ui.REQ_CARD_JS}</script>"
                        # 모델·effort 짝 맞추기(이슈 #20644) — 발사 칸이 지금 없어도 화면 갱신으로 설 수 있어 늘 싣는다
                        + ui.modelpick_tags(driver.pick_data())
                        + f"<script>{ui.LINEAGE_JS}</script><script>{ui.FACETAB_JS}</script><script>{ui.IDACTS_JS}</script>"
                        + (f"<script>{ui.LIVEWATCH_JS}</script>" if watch else "")
                        + (customer_doors.assets(token) if whos is not None else "")
                        + _HEAD_NOSCRIPT
                        # 기록의 답 그림 줄은 누르면 같은 화면 덮개(이슈 #2403 판단 25, `timeline._answer_strip`)
                        + f"<script>{ui.TALKMEDIA_JS}</script>"
                        # 이슈 창·따로 창(이슈 #20445 판 1) — 표지 문서이거나 설정이 `page` 가 아닐 때만(따로 자산)
                        + flow_view.issuewin_doc_tags()
                        # 옛 해시 넘김(이슈 #2245 대응표 17) — 세션 대화가 이 면에 있던 때의 `#sessionchat` 링크는 대화 면으로
                        + "<script>(function(){var a=document.querySelector('nav.faces a[href$=\"/talk\"]');"
                          "if(location.hash==='#sessionchat'&&a)location.replace(a.href);})()</script>",
                        active="/issues", fresh=f"issue:{row['id']}",
                        # 폰 떠 있는 메뉴 「이 화면」(이슈 #20111 판 4 결정 47) — 고정한 이슈는 고정 칸이 켜진다
                        acts=acts,
                        act_pressed={"pin": pinned, **({"watch": watch[0]} if any(a[0] == "watch" for a in acts) else {})},
                        # 폰 단계 칸 문서의 머리 글 셋(이슈 #20200 판 2) — 칸 문서가 아니면 안 준 것과 같다
                        head=(str(row["title"] or ""), f"#{row['id']}", talkview.faces_items(row["id"], "info")))


def _recheck_line(row, token):
    """정보 면 머리 줄 바로 뒤 형제 줄(이슈 #20147 규칙 자, 계획 1절 다) — 머리 줄은 조각 다시 받기로 통째 바뀌어 그 안에 두지 않는다."""
    import recheck_view     # 함수 안 — recheck_view 가 이 모듈을 싣는다(순환)
    return recheck_view.head_line(row, token=token, today=tracker.today_str())


# 조각은 coord-launch 로만 띄운다(이슈 #841 spec 8) — `parent` 와 즉시 발사(`now`)를 같이 달라는
# 만들기 요청의 거절 사유. `bin/issue-new` 도 같은 글을 한 벌 가진다(bin 은 issues 를 임포트하지
# 않는다 — tests/test_issue_new_cli.py 가 두 값이 같음을 잰다).
PARENT_NOW_REASON = "조정 하위 이슈는 coord-launch 로 띄운다 — --now 를 빼라"


def _create_refused(why, hint=""):
    """`handle_create` 의 거절 — 400 쪽지이고 아무것도 안 만들었다(리다이렉트 위치는 비어 있다)."""
    return 400, ui.page("이슈", ui.alert("만들지 않았다", why, hint), active="/issues"), ""


def _create_parent(conn, raw):
    """`handle_create` 의 parent 폼 값(`12` 또는 `#12`) → (부모 id, 거절 사유). 사유가 있으면
    id 는 None. 숫자는 아스키 아홉 자리 안쪽만 받는다 — `isdigit` 은 `'²'` 를 숫자로 보는데
    `int()` 가 못 읽고, `isdecimal` 도 4300 자리 넘는 문자열에서는 `int()` 가 던진다
    (`parse_issue_path` 독스트링의 함정)."""
    num = raw[1:] if raw.startswith("#") else raw
    if not re.fullmatch(r"[0-9]{1,9}", num):
        return None, f"부모는 이슈 번호다: {raw!r}"
    pid = int(num)
    parent = tracker.get(conn, pid)
    if parent is None:
        return None, f"부모 #{pid} 이 없다"
    if parent["state"] == "done":
        return None, f"부모 #{pid} 은 닫혔다 — 닫힌 이슈 밑에 하위 이슈를 만들지 않는다"
    return pid, ""


def project_ids_of(conn, values):
    """프로젝트 값 목록(id 나 키, 한 값에 쉼표로 여럿도) → (id 목록, 거절 사유) — 이슈 #2294 판 C 3.6 의 새 이슈 폼·
    `bin/issue-new --project`·`bin/issue set --project` 가 같이 쓴다. 빈 값은 건너뛴다. 없는 id·키가 하나라도 있으면
    사유를 돌려주고 목록은 비운다(부분 적용은 화면과 DB 가 어긋난 채 성공처럼 보인다 — `set_issue_projects` 와 같은 논거)."""
    out, missing = [], []
    for raw in values:
        for part in str(raw or "").split(","):
            part = part.strip()
            if not part:
                continue
            row = tracker.project_get(conn, int(part) if re.fullmatch(r"[0-9]{1,9}", part) else part)
            if row is None:
                missing.append(part)
            elif row["id"] not in out:
                out.append(row["id"])
    if missing:
        return [], f"없는 프로젝트다: {', '.join(missing)}"
    return out, ""


def handle_create(form):
    """빠른등록. 302 에 ?added=<id> 를 실어 화면이 토스트로 '담겼다'를 말하게
    한다 — 무피드백이 연타를 부르고 연타가 중복을 만들었다(2026-08-14 실사용).
    같은 제목 10초 가드(tracker.recent_by_title)에 걸리면 새로 만들지 않고 기존
    id 로 같은 토스트를 낸다 — 사용자 눈엔 '한 번 담김'이라는 사실만 남는다.

    refine=1('다듬어 담기', 이슈 #55)이면 등록 직후 그 이슈에 재해석 세션을
    발사한다. 발사 실패해도 302 — 등록은 이미 사실이고, 상세의 재해석 버튼이
    복구 수단이다(메모 업로드의 발사 실패 처리와 같은 논거). 연타는 제목 10초
    가드가 같은 id 를 돌려주고 재해석 가드가 재발사를 거절해 이중으로 막힌다.

    **dedup 히트도 「클로드에게」 의도는 삼키지 않는다**(접면 리뷰 Important,
    이슈 #200) — 같은 제목을 10초 안에 「담기」→「클로드에게」(또는 그 반대)로
    다시 누르면, 가드가 새 행을 안 만드는 대신 두 번째 제출의 owner 를 기존
    행에 반영한다. **비어 있지 않은 쪽으로만 승격**한다: 이번 제출이
    to_claude=1 이고 기존 행 owner 가 '' 일 때만 `tracker.update` 를 부른다 —
    반대(클로드→일반 재클릭)로 owner='' 되돌림은 하지 않는다. 「담기」재클릭이
    이미 확정된 위임을 조용히 지우면 안 된다.

    등록 기본값(prio·kind·owner·size·tags·channel)은 `/settings` 의 `issue.*`
    (이슈 #240 C6, `defaults.load(conn, "issue")`) — 행이 없으면 `tracker.create`
    시그니처 기본값과 같다(size 만 예외 — 공장값이 'M', 이슈 #703). 「클로드에게」
    버튼은 `issue.owner` 보다 우선하고, 폼이 태그를 명시하면 그 값이 이긴다.
    size 도 같은 관용이다 — 폼(`bin/issue-new --size`)이 실으면 그 값이
    공장값보다 이긴다(tags 줄과 같은 계약). 폼도 공장값도 비면 create 가
    거절한다(크기 게이트).

    parent(이슈 #841 spec 11.4) — 조정자가 조각을 만들 때 쓴다. 누구나 쓸 수 있다.
    폼 `parent`(`12` 또는 `#12`)가 있으면 그 이슈 밑에 만든다(`parent_id`). 부모가 없거나
    닫혔거나 번호가 아니면 400 이고 **아무것도 안 만든다**. 검사는 제목 10초 가드보다
    앞이다 — 가드에 걸려 기존 id 를 돌려주는 갈래는 종전대로 그 이슈의 부모를 안 바꾸지만,
    요청 자체가 어긋났으면 그 갈래로도 「담겼다」를 돌려주지 않는다.

    now(`bin/issue-new --now`) — 등록 직후 즉시 발사가 이어진다는 표시다. 이 함수는 그것으로
    아무것도 발사하지 않는다. 다만 `parent` 와 같이 오면 **아무것도 만들기 전에** 400 이다
    (`PARENT_NOW_REASON` — 이슈 행도 로그도 없다): 조각은 `coord-launch` 로만 띄운다. 즉시
    발사는 원장·의존 판정을 건너뛰기 때문이다. 부모 번호를 보기 전에 거르므로 부모가 어긋난
    요청도 이 사유가 먼저다. `parent` 없는 `now` 는 이 함수에서 아무 일도 안 한다.

    req(이슈 #1556) — 폼 `req` 는 `<요건 번호>`·`none`·`new` 다. 어느 요건에 달지는 `requirement.resolve_new` 가
    정한다: 묶인 세션이면 그 이슈의 요건을 잇고, 묶이지 않은 세션이 `issue-new` 로 오면 `--req` 를 요구하며 거절한다
    (아무것도 안 만든다). `new` 면 새 이슈가 요건이 된다. `requester`·`recipient` 는 그대로 칸에 싣는다."""
    back = safe_back(_f(form, "back"))
    if _f(form, "parent").strip() and _f(form, "now") == "1":
        return _create_refused(PARENT_NOW_REASON)
    try:
        conn = tracker.connect()
        try:
            iid, why, hint = create_core(conn, form)
            if why:
                return _create_refused(why, hint)
            if iid and _f(form, "refine") == "1" and not driver.pins():      # 상자는 등록만 한다(이슈 #20643)
                row = tracker.get(conn, iid)
                if row is not None:
                    _launch_reinterpret(conn, row)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if iid:
        # 빠른등록 302 — back 이 필터를 실으면(`/issues?state=…`, spec 1-1) `?` 가 아니라 `&` 로 잇는다.
        return 200, "", f'{back}{"&" if "?" in back else "?"}added={iid}'
    return 200, "", back


def _bound_assignee(conn, sid):
    """부모 없이 `issue-new` 로 온 세션의 새 이슈가 이을 팀 담당(이슈 #20113) — 그 세션이 묶인 팀 이슈들의 담당이 하나로 모이면 그
    사람, 없거나 갈리면 None. 판 밖 등록은 `--dep` 만 걸고 부모를 비워 `teamsync.inherit` 을 못 탄다 — 담당이 비면 머지 뒤
    발사에서 어느 PC 도 고르지 않는다. 발사·이어달리기로 묶인 이슈가 없으면 붙은 이슈(사람이 연 세션의 attach, 수리 세션)를 본다 —
    `_spawn_origin` 과 같은 순서다. `bound_issues` 는 위임 처분의 신원 검사도 써서 넓히지 않는다. 하나로 모이지 않으면(개인 이슈
    세션, 갈림, 묶인 이슈 없음) 이 콘솔의 사람이다(이슈 #20177) — 세션을 띄운 사람이 담당이라 자동 발사가 담당 없음으로 멈추지 않는다."""
    ids = requirement.bound_issues(conn, sid) or [r["issue_id"] for r in tracker.issues_of_session(conn, sid)]
    who = {(tracker.get(conn, i) or {}).get("assignee") or "" for i in ids
           if tracker.teamsync_for_issue(conn, i) is not None} - {""}
    return who.pop() if len(who) == 1 else tracker.console_login(conn)


def create_core(conn, form, *, src_detail="빠른등록 폼", repo=None, dedup=True, source=""):
    """`handle_create` 의 담기 알맹이 → (iid, 거절 사유, 귀띔). 사유가 있으면 아무것도 안 만들었다(iid None).

    다듬어 담기(`refine`)의 재해석 발사는 여기서 하지 않는다 — 부르는 쪽 몫이다. 새 이슈 판의 한 번 길
    (`newissue.handle_post`, 이슈 #2344 판 3)은 첨부를 다 올린 **뒤에** 띄워야 그 세션 프롬프트에 첨부 줄이 실린다
    (r1 점검 문항 23). `parent`+`now` 거절은 `handle_create` 가 연결 앞에서 먼저 잰다(새 이슈 판은 두 칸을 싣지 않는다).
    `src_detail` 은 화면 폼이 심는 출처 글(`web`) — CLI 가 헤더로 심은 `cli` 는 덮지 않는다. `repo` 는 저장소를 정해 주는
    화면이 준 키다(이슈 #20028, 빈 글은 「어느 저장소도 아니다」) — 주면 폼의 태그가 빈 글이어도 등록 기본 태그로 안 돌아가고, 제목이 같아도
    저장소가 다른 이슈는 다른 일이라 10초 가드가 안 잡는다. None 이면 그런 화면이 아니다. `dedup` 이 거짓이면 10초 가드를 안 쓴다 —
    정리한 글에서 만드는 창(이슈 #20856)은 고른 주제가 다르면 제목이 같아도 다른 이슈이고, 두 번 누름은 제 열쇠로 막는다.
    `source` 는 이슈와 한 거래로 적는 열쇠다(이슈 #20897) — 같은 열쇠의 이슈가 이미 있으면 만들지 않고 그 이슈의 지금 번호를 준다. 만든 직후
    콘솔이 죽어 부른 쪽이 번호를 못 적었어도 다시 부르면 앞의 이슈를 찾는다."""
    # API 구동기의 상자가 보낸 등록(이슈 #20643) — 띄우지 않는 새 이슈 하나만 만든다. 다른 요청은 `box` 가 거짓이라 그대로다
    box = bool(driver.pins())
    box_from = None
    if box:
        box_sid = tracker.src_planted()[2]
        box_from, why = disposition.box_origin(conn, box_sid)
        why = why or disposition.box_tags_why(conn, box_sid, _f(form, "tags"))
        if why:
            return None, why, ""
    to_claude = _f(form, "to_claude") == "1" and not box
    parent_raw = _f(form, "parent").strip()
    parent = None
    if parent_raw:
        parent, why = _create_parent(conn, parent_raw)
        if why:
            return None, why, "부모 번호를 확인해라"
    # 요건 줄(이슈 #1556) — 어느 요건에 달지. 묶이지 않은 세션의 `issue-new` 는 여기서 거절한다.
    kind, detail, sid = tracker.src_planted()
    req_arg = _f(form, "req").strip()
    now = _f(form, "now") == "1"
    req_id, inherit, why = requirement.resolve_new(
        conn, sid=sid, cli=(kind, detail) == ("cli", "issue-new"), parent_id=parent,
        req_arg=req_arg, now=now)
    if why:
        return None, why, ""
    # 저장소 태그(이슈 #2005) — 부모·묶인 이슈의 `repo:` 를 잇고, 못 정한 세션의 `issue-new` 는 거절한다.
    # `--now`·`--req` 도 건너뛰지 않는다. 폼이 태그를 안 실으면 등록 기본 태그 위에 붙인다.
    d = defaults.load(conn, "issue")
    tags, why = repos.resolve_new_repo(
        conn, sid=sid, cli=(kind, detail) == ("cli", "issue-new"), parent_id=parent,
        tags=_f(form, "tags") or (d["issue.tags"] if repo is None else ""))
    if why:
        return None, why, ""
    # 묶을 프로젝트(이슈 #2294 판 C 3.6) — 폼 칸 `project`(여럿)는 id 나 키다(`bin/issue-new --project <키>`).
    # 만들 때 넘겨야 팀 판정이 한 번에 선다. 모르는 것이 하나라도 있으면 아무것도 안 만든다.
    pids, why = project_ids_of(conn, form.get("project") or [])
    if why:
        return None, why, "프로젝트 키를 확인해라"
    if box and (why := disposition.box_team_why(conn, box_sid, tags)):
        return None, why, ""
    def by_source():
        had = tracker.row_by_source_any_kind(conn, source)
        return tracker.forward_sealed(conn, had["id"]) if had else None
    if source and (had := by_source()):
        return had, "", ""
    iid = tracker.recent_by_title(conn, _f(form, "title")) if dedup else None
    if iid is not None and repo is not None and repos.issue_tag_repo(conn, iid) != repo:
        iid = None
    if box and iid is not None:     # 이미 있는 이슈의 번호를 알려 주지도, 담당을 바꾸지도 않는다
        return None, disposition.BOX_SAME_TITLE, ""
    if iid is None:
        # 출처(이슈 #619 A2) — `bin/issue-new` 가 헤더로 심어 둔 `cli`
        # 는 덮지 않는다. 이 라우트 하나를 브라우저 폼과 CLI 가 나눠
        # 쓰므로, 묻지 않고 `web` 을 심으면 CLI 가 폼으로 둔갑한다.
        src = (None if tracker.src_kind_now() == "cli"
               else ("web", src_detail))
        iid = tracker.create(conn, _f(form, "title"),
                             body=_f(form, "body"),
                             tags=disposition.box_hold_tags(tags) if box else tags,
                             prio=d["issue.prio"], kind=d["issue.kind"],
                             channel=d["issue.channel"],
                             size=(_f(form, "size")
                                   or d["issue.size"] or None),
                             owner=("" if box else "claude" if to_claude
                                    else d["issue.owner"]),
                             parent_id=parent, src=src, from_id=box_from,
                             is_req=(req_arg == "new" and not now), req_id=req_id,
                             inherit_req=inherit, requester=_f(form, "requester").strip(),
                             recipient=_f(form, "recipient").strip(), projects=pids,
                             assignee=(_bound_assignee(conn, sid) if parent is None and sid
                                       and (kind, detail) == ("cli", "issue-new") else None),
                             source=source, src_mid=tracker.src_mid_now())    # 짝 기록(이슈 #20161 판 2)
        if not iid and source:      # 위에서 찾은 뒤 다른 프로세스가 먼저 만들었다
            iid = by_source()
        if box and iid:
            disposition.box_record(conn, box_from, iid, _f(form, "title"), box_sid)
    elif to_claude:
        row = tracker.get(conn, iid)
        if row is not None and row["owner"] == "":
            tracker.update(conn, iid, owner="claude")
    _entrusted(conn, iid)
    return iid, "", ""


def _entrusted(conn, iid):
    """조수가 사람 글(`--src-mid`)을 이슈 `iid` 에 맡겼으면 그 글의 처리를 남긴다(이슈 #20836, `said.entrusted`)."""
    import said    # 함수 안 — said 가 이 모듈을 부른다
    said.entrusted(conn, iid)


def _open_child(conn, iid):
    """가장 최근에 등록된 **열린** 후속(자식). 없으면 None.

    `parent_id=?` 는 유니크 필터가 아니다 — 조각이 이 부모 밑에 있으면
    그것도 걸려 "열린 후속이 있다"로 오판한다(코드리뷰 Important 1).
    `issue_task` 뷰를 봐야 조각을 안 센다.

    판 밖 후속(`tracker.OUTSIDE_TAG`, 이슈 #1799)은 건너뛴다 — 부모 합격선 밖에 일부러 둔 일이라, 부모의 미응답 결정이
    그리로 이월되면(`_carry_decisions`) 그 결정은 다른 일의 결정함에 묻힌다."""
    for r in conn.execute(
            "SELECT id, tags FROM issue_task WHERE parent_id=? AND state<>'done'"
            " ORDER BY id DESC", (iid,)):
        if not tracker.is_outside(r):
            return r
    return None


def _page_only(rows):
    """남은 결정이 제 화면에서만 답하는 카드(비밀값, 확인자)뿐인가 — 그때는 닫기 거절문이 `--via-session` 을 권하지 않는다. 그 길은 어차피
    거절되고, 비밀값 카드에 권하면 값을 명령줄에 붙이게 된다(이슈 #20726)."""
    return all(tracker.is_page_opts(tracker.decision_options(r)) for r in rows)


def _choices(*items):
    """닫기 거절문의 택일 목록 — 빈 것은 빼고 번호를 매긴다."""
    return "\n".join(f"  {n} {t}" for n, t in zip("①②③", filter(None, items)))


def _talk_carry_refusal(conn, iid, kid_id, pending, bin_):
    """대화 때의 열린 결정이 있는데 열린 후속 `kid_id` 가 팀 이슈라 넘길 수 없으면 닫기 거절문, 아니면 빈 글(이슈 #20544)."""
    import plainchat    # 함수 안 — plainchat 이 이 모듈을 부른다
    held = plainchat.kept_from(conn, kid_id, pending)
    if not held:
        return ""
    heads = "\n".join(f"  - {iid}.{e['seq']} {e['title'].replace(chr(10), ' ')[:80]}" for e in held[:DECISION_HEADS_MAX])
    rest = len(pending) - len(held)
    return (f"대화 때 올린 미응답 결정 {len(held)}건을 후속 #{kid_id} 로 넘길 수 없다 — #{iid} 를 닫지 않았다.\n{heads}\n"
            "후속이 팀 이슈라, 넘기면 혼자 한 대화의 물음이 팀원에게 보이고 되돌릴 수 없다. 택일:\n"
            + _choices(
                "답이 필요하면 닫지 말고 표식을 달고 멈춰라 — 사람이 답하면 이 번호에 세션이 다시 뜬다:\n"
                f"     {bin_}/issue-wait-decision {iid}",
                None if _page_only(held) else
                "사용자가 대화로 답했으면 그 원문을 옮겨 적고 다시 닫아라:\n"
                f'     {bin_}/issue-answer {iid}.<번호> <선택지번호> --via-session "<사용자 원문>"',
                "더는 필요 없으면 사유를 남기고 닫아라"
                + (f"(이슈가 된 뒤의 미응답 {rest}건은 후속으로 넘어간다)" if rest else "") + ":\n"
                f'     {bin_}/issue-close {iid} "<요약>" --drop-decisions "<사유>" --end <완료|절단|인계>'))


def _carry_decisions(conn, iid, kid_id, pending):
    """미응답 `[결정 필요]` 를 열린 후속으로 이월(이슈 #107 2항). 옮긴 수 반환.

    닫기 경로(handle_close_api)와 완료 드래그(handle_reorder)가 **같은 몸통을
    쓴다** — 두 벌로 두면 한쪽만 접두어를 지키거나 한쪽만 이월 로그를 남기는
    어긋남이 생긴다(#106 durable: 같은 폼이 두 벌이면 공용 빌더로 뽑아라).

    2026-09-08 이전에는 `[결정 필요] (#N 이월) …` 로그를 **복제**만 했다 —
    같은 질문이 사슬을 따라 4번까지 늘어나고(실측 136건 중 44건이 이월
    접두어), 원본 행은 닫힌 이슈에 `state='open'` 그대로 남아 대기함에서
    안 보였다(#404 Task 11). 이제는 행 자체를 옮긴다: 새 이슈에
    `carried_from` 으로 이어진 열린 행을 만들고, 원본을 `carried` 로 닫아
    `carried_to` 로 그 새 행을 가리키게 한다.

    `pending` 은 **호출자가 이미 읽은** `tracker.unanswered_decisions` 결과다
    (Ruling R17) — 여기서 다시 조회하지 않는다. 게이트가 "이만큼 이월한다"고
    판정한 집합과 실제로 이월하는 집합이 어긋나면(그 사이 다른 writer가 답을
    달았다든지) 게이트의 카운트·문구와 실제 결과가 따로 논다 — 그래서 행마다
    `tracker.claim_decision_carried` 로 조건부 확정을 먼저 받는다(Ruling
    R22): 게이트의 읽기와 이 함수의 쓰기 사이에 사람이 답했으면 그 행은
    건너뛴다(로그도 자식 행도 안 만든다) — 사람 답을 이월이 덮으면 안
    된다. **반환값·부모 트레일 로그는 실제로 이월된 수**다 — `len(pending)`
    이 아니라, 경합으로 건너뛴 행을 뺀 수다.

    **대화 때의 결정은 팀 이슈로 넘기지 않는다**(이슈 #20544, `plainchat.kept_from`) — 넘기면 혼자 한 대화의 물음이 팀 서버로
    나가고 되돌릴 수 없다. 말은 부르는 쪽의 문턱이 먼저 하고, 여기는 어느 길로 와도 건너뛰는 마지막 막이다.

    **확인자 카드(이슈 #20731)는 넘기지 않고 거둔다**(`proofask.put_away`) — 띄울 글과 회차가 닫는 이슈의 것이다."""
    import plainchat    # 함수 안 — plainchat 이 이 모듈을 부른다
    held = {e["id"] for e in plainchat.kept_from(conn, kid_id, pending)}
    driver.pin(conn, kid_id)        # 상자가 쓴 물음이 그 판으로 간다(이슈 #20637)
    carried_ids = []
    for e in pending:
        if e["id"] in held:
            continue
        if tracker.is_proof_opts(tracker.decision_options(e)):
            import proofask     # 함수 안 — proofask 가 decisions 와 dispatch 를 싣는다
            proofask.put_away(conn, e["id"])
            continue
        # `issue_decision` 에 직접 SQL 을 쏘지 않는다 — 상태 전이는 전부
        # tracker.py 헬퍼를 거친다(claim/link 둘 다). 여기서 바로 UPDATE 를
        # 쏘면 검증·commit 규약이 모듈마다 갈린다(독립 리뷰 Important 2).
        if not tracker.claim_decision_carried(conn, e["id"]):
            continue        # 이미 사람이 답했다 — 이월하지 않는다(R22)
        body = e["text"].strip()
        if body.startswith(tracker.DECISION_PREFIX):
            body = body[len(tracker.DECISION_PREFIX):].strip()
        # 로그를 **먼저** 남기고 그 id 를 새 결정 행에 묶는다(Ruling R3).
        # 이월 로그도 `[결정 필요]` 로 시작하므로 — 접두어를 유지한 채 옮기는
        # 것은 후속 이슈에서도 같은 게이트·알림·프롬프트 주입이 다시 걸리게
        # 하기 위해서다(이슈 #107 2항) — 안 묶으면 Task 12 백필이 이 로그를
        # 훑어 **같은 질문의 두 번째 행**을 만든다. `idx_decision_log`
        # 유니크 인덱스와 `decision_from_log` 의 기존-행 반환이 이중 방어다.
        # NULL log_id 를 남기면 `upstream_guidance` 의 picked 집합에서도
        # 여러 NULL 이 하나로 뭉개진다.
        lid = tracker.add_log(conn, kid_id,
                              f"{tracker.DECISION_PREFIX} (#{iid} 이월) {body}")
        new_id = tracker.add_decision(
            conn, kid_id, log_id=lid, title=e["title"], body=e["body"],
            options=tracker.decision_options(e), default_opt=e["default_opt"],
            default_note=e["default_note"], carried_from=e["id"])
        if e["deferred_at"]:
            # 사람이 밀어 둔 결정은 이월해도 밀어 둔 채다(이슈 #1936 리뷰) — 안 이으면 이슈 닫기라는 기계 경로가
            # 그 결정을 맨 위로 되올리고 재알림까지 보낸다. 되올리는 것은 사람뿐이다.
            tracker.defer_decision(conn, new_id, True, at=e["deferred_at"])
        # link 는 claim 뒤에만 부른다 — 새 행의 id 가 그때야 생긴다.
        tracker.link_decision_carried(conn, e["id"], new_id)
        launchmode.carry(conn, e["id"], new_id, kid_id)      # 승인 카드면 옮겨 간 카드의 답도 승인이다(이슈 #20611)
        import secretask    # 함수 안 — secretask 가 decisions 를 싣는다
        secretask.carry(conn, e["id"], new_id, kid_id)       # 비밀값 카드면 후속 이슈의 카드가 값을 받는다(이슈 #20726)
        import settle
        settle.carry(conn, e["id"], new_id, kid_id)          # 종류를 단 물음의 기록도 카드를 따라간다(이슈 #20794)
        carried_ids.append(e["id"])
    n = len(carried_ids)
    if n:
        # 실제로 옮긴 게 없으면(전부 경합에서 졌으면) 이월 로그를 안 남긴다
        # — "미응답 0건 → #kid" 는 이월이 일어난 척하는 거짓 흔적이다.
        tracker.add_log(conn, iid, f"[결정 이월] 미응답 {n}건 → #{kid_id}")
    return n


def handle_reorder(form):
    """순서 끌기 저장(일정 화면, `web/reorder.js`) — fetch 전용이라 다른 handle_* 와 달리 HTML 페이지가 아니라 짧은 평문을
    낸다(JS 는 페이지를 못 그린다). 성공 본문은 정확히 'ok' — JS 가 상태코드에 더해 이 문자열까지 대조한다. 200 에
    HTML(오류 화면)이 실려 오는 기존 관례와 성공을 구분하기 위해서다. 실패 시 JS 가 알리고 새로고침해 서버 순서를 다시 보여준다.

    `ids` 는 rank 컨테이너의 순서(rank 1..N)다. 걷은 상태별 목록만 보내던 `to`·`sid`·`confirm`·`pin`(이슈 #20619)은 순서도
    상태도 쓰지 않고 400 이다 — 켜 둔 옛 탭의 끌기가 여기 닿는다."""
    if any(_f(form, k) for k in ("to", "sid", "confirm", "pin")):
        return 400, oldissues.WRITE_GONE, ""
    ids = [s for s in _f(form, "ids").split(",") if s]
    try:
        conn = tracker.connect()
        try:
            if not (ids and tracker.reorder(conn, ids)):
                return 400, "bad ids", ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, str(e) or e.__class__.__name__, ""
    return 200, "ok", ""


def handle_date(iid, form):
    """끌기로 옮긴 이슈 날짜 저장(이슈 #37) — `handle_reorder` 와 같은
    평문 계약('ok' 또는 짧은 사유, fetch 전용).

    갈래가 둘이다 — `date`(절대 날짜)와 `clear=1`.
    상대 이동량(delta) 갈래는 로드맵과 함께 걷혔다(#2348 판 3) — `delta` 키는 읽지 않는다.

    - `date`(간트 **마감 놓기**, 이슈 #141 · 달력 보기 끌기) — **절대 날짜**를 받는다.
      값이 없는 마감을 새로 정하는 동작도 같은 갈래다. 여기선 "여기다"가 곧 값이라
      현재 값을 안 읽는다. 범위는 `tracker.norm_iso_date` 가 접는다(연도 2000~2100).

    **"끝난 이슈의 마감은 못 건드린다"는 규칙은 서버가 아니라 렌더 측에 산다**
    (`plan._lifecycle_marks(due_drag=…)` 가 실적 행에 손잡이를 안 준다). 화면 밖에서
    오는 POST 는 통과시킨다 — 문서가 서버 계약인 것처럼 읽히지 않게 여기 적어 둔다(독립 리뷰 I5).

    - `clear=1`(달력 **마감 해제**, 이슈 #240 D) — 값을 NULL 로 접는다
      (`tracker.update` 가 due/promised 의 빈 값을 NULL 로 만든다). 빈 `date=`
      로 표현하지 않는 이유: 콘솔의 `parse_qs` 가 빈 값을 버려 키 자체가
      사라지고, 그걸 살리면 다른 폼의 의미가 바뀐다. 화면은 두 길로 온다 —
      트레이 드롭(fetch, 평문 'ok')과 블록 옆 ⊘ 폼(`back` 을 실어 302).

    둘 중 **정확히 하나**만 받는다 — 둘 다 오면 어느 쪽 의도인지 서버가
    고를 일이 아니라 거절한다."""
    field = _f(form, "field")
    if field not in ("due", "promised"):
        return 400, "옮길 수 없는 필드다", ""
    date_raw = _f(form, "date", None)
    # 계약은 `clear=1` 이다 — 키의 존재가 아니라 값을 본다(`clear=0` 은 아무
    # 동작도 아니라 400, 독립 리뷰 Minor 5).
    clear = _f(form, "clear", None) == "1"
    if (date_raw is not None) + clear != 1:
        return 400, "date·clear 중 하나가 필요하다", ""
    back = safe_back(_f(form, "back")) if _f(form, "back") else ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, "없는 이슈다", ""
            if clear:
                new = None
            else:
                new = tracker.norm_iso_date(date_raw)
                if new is None:
                    return 400, "날짜 형식이 아니다", ""
            saved = tracker.update(conn, iid, **{field: new})
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, str(e) or e.__class__.__name__, ""
    if not saved:
        return 400, "저장되지 않았다", ""
    # 폼(⊘ 마감 빼기)은 화면으로 돌아간다 — `handle_sched` 의 행 버튼과 같은
    # 이중 계약(fetch 는 'ok', form 은 back 으로 302).
    return (302, "", back) if back else (200, "ok", "")


def handle_sched(iid, form):
    """일정 화면(이슈 #49)의 편성 조작 — 기간 조정(days)·제외/복귀(mode).

    두 계약이 한 경로에 산다: 막대 손잡이 드래그(fetch)는 `days` 를 보내고
    평문 'ok' 를 기대하며(handle_reorder 계약), 행 버튼(form)은 `back` 을
    실어 302 로 화면에 돌아온다. `days=0` 은 해제(수동 기간 → 자동 계산) —
    콘솔의 parse_qs 는 빈 값을 버리므로 "" 는 토큰이 될 수 없다(spec).
    `back` 은 기존 `safe_back` 허용목록으로 접는다 — startswith("/") 자작
    가드는 `//evil` protocol-relative 를 통과시킨다(독립 리뷰 I3)."""
    back = safe_back(_f(form, "back")) if _f(form, "back") else ""
    days_raw = _f(form, "days", None)
    mode_raw = _f(form, "mode", None)
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, "없는 이슈다", ""
            if days_raw is not None:
                try:
                    days = float(days_raw)
                except ValueError:
                    return 400, "기간이 수치가 아니다", ""
                saved = tracker.set_plan_days(
                    conn, iid, None if days == 0 else days)
                what = "기간"
            elif mode_raw is not None:
                if mode_raw not in ("off", "auto"):
                    return 400, "모르는 모드다", ""
                saved = tracker.set_sched(
                    conn, iid, "off" if mode_raw == "off" else "")
                what = "편성"
            else:
                return 400, "days 또는 mode 가 필요하다", ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, str(e) or e.__class__.__name__, ""
    if not saved:
        return 400, f"{what}이 범위 밖이다", ""
    if back:
        return 302, "", back
    return 200, "ok", ""


# 편집 폼이 「다음 발사」 두 칸을 실었다는 표식(이슈 #1400 머지 전 리뷰). 브라우저 POST 는 `console._do_post` 의
# `parse_qs(raw)`(빈 값 버림)를 지나 「정하지 않음」을 고른 칸이 키째 사라진다 — 키 유무로는 지우기와 「칸이 없는
# 옛 폼」을 못 가른다. 그 전역 해석은 다른 폼 전부가 기대는 계약이라 건드리지 않고, 이 표식으로 가른다.
PRESET_FORM_MARK = "launch_preset_form"


MODE_UNSET = "-"      # 「방향」 칸의 「정하지 않음」 — 빈 값이면 브라우저 POST 에서 키째 사라져 칸이 없는 옛 폼과 못 가른다


def _mode_field(row):
    """이슈 정보 폼의 「방향」 칸(이슈 #20611). 그릴 때의 값을 함께 싣는다 — 사람이 바꾼 때만 저장한다(`_preset_form_fields`)."""
    now = launchmode.recorded(row) or MODE_UNSET
    return (ui.hidden("launch_mode_was", now)
            + _frow(_fld("방향", _select("launch_mode", ((MODE_UNSET, "정하지 않음"),) + SESSION_MODE_OPTIONS, now,
                                                  ' autocomplete="off"'))))  # 되살린 값은 「사람이 바꿈」으로 읽힌다


def _preset_form_fields(form):
    """편집 폼 제출 → 판 발사 옵션 칸. 표식이 있으면 모델·effort 두 칸을 늘 쓴다(없는 칸 = 빈 값 = 지움), 없으면(칸이 생기기
    전에 열어 둔 옛 탭) 정해 둔 값을 안 건드린다.

    방향은 화면의 사람이 바꾼 때만 싣는다. 폼을 열어 둔 사이 뜬 회차가 적은 방향을 옛 값으로 덮거나 세션이 바꾸면 머지 승인
    막이(`launchmode.lacking`)가 풀린다."""
    if PRESET_FORM_MARK not in form:
        return {}
    out = {k: _f(form, k) for k in ("launch_model", "launch_effort")}
    mode = _f(form, "launch_mode")
    if mode and mode != _f(form, "launch_mode_was") and tracker.by_hand_now():
        out["launch_mode"] = "" if mode == MODE_UNSET else mode
    return out


@tracker.manual_entry
def handle_update(iid, form):
    """상세 편집 저장.

    제목을 비운 채 저장하면 `tracker.update` 가 그 키만 버려 이전 제목이 남는다.
    조용히 넘어가면 사용자는 '고쳐졌다'고 믿으므로, 여기서 화면으로 알린다 —
    나머지 필드는 이미 저장된 뒤다."""
    back = safe_back(_f(form, "back"))
    blank_title = not _f(form, "title").strip()
    new_state = _f(form, "state", "open")
    unblocked = []
    try:
        conn = tracker.connect()
        try:
            prev_row = tracker.get(conn, iid)
            prev_state = prev_row["state"] if prev_row else None
            if why := _session_hold_refusal(iid, prev_state, new_state):
                return _hold_refused_page(iid, why)
            team_was = tracker.team_was(conn, iid) if prev_row else None
            if new_state == "done" and prev_state not in (None, "done"):
                refused = _session_close_refusal(iid, "편집 폼 저장(/issues/<N>)")
                if refused is not None:
                    return refused
                # 편집 폼의 완료도 사람 완료 경로다(이슈 #1473 리뷰 I1) — 상태 폼·사이드바와 같은 경고.
                warn = _register_ask_gate(conn, iid, form, "")
                if warn is not None:
                    return warn
            saved = tracker.update(conn, iid, title=_f(form, "title"),
                                   body=_f(form, "body"),
                                   state=new_state,
                                   prio=_f(form, "prio", "normal"),
                                   tags=_f(form, "tags"),
                                   due=_f(form, "due"),
                                   today_on=_f(form, "today_on"),
                                   kind=_f(form, "kind", "normal"),
                                   requester=_f(form, "requester"),
                                   channel=_f(form, "channel"),
                                   promised=_f(form, "promised"),
                                   size=_f(form, "size"),
                                   sessions=_f(form, "sessions"),
                                   owner=_f(form, "owner"),
                                   maint=_f(form, "maint"),
                                   support_url=_f(form, "support_url"),
                                   **_preset_form_fields(form))
            # 선행 해제 재료(이슈 #192 최종 리뷰 F1) — 편집 저장도 done 전이의
            # 사람 경로다(handle_state 와 같은 순서 논거: update 성공 뒤에
            # 모은다). prev_state 가드가 필요한 이유는 handle_state 와 다르다
            # — 이 폼은 "이미 done 인 이슈를 제목만 고쳐 다시 저장"해도 state
            # 필드가 그대로 "done" 으로 제출된다. 가드가 없으면 저장할 때마다
            # 같은 알림이 재발행된다 — 알림 dedup(같은 (uid, by_iid) 키)에
            # 기대지 않는다(최종 리뷰 명시 요구, chain_done 류와 달리 여기는
            # 재발행 자체가 함정이라 dedup 을 안전망으로 쓰지 않는다).
            if saved and new_state == "done" and prev_state != "done":
                try:
                    unblocked = tracker.done_facts(conn, iid).unblocked
                except sqlite3.Error:
                    unblocked = []
            # 프로젝트 다중지정 — 편집 폼만 이 그룹을 싣는다(다른 핸들러 경유
            # 경로 없음, 1차 select 와 같은 논거). 체크 해제 전부 = 빈 목록 =
            # 전체 해제가 의도다.
            proj_ok = True
            ms_ok = True
            link_err = None
            if saved:
                # 연결 두 write 는 **따로 감싼다**(독립 리뷰 I3). 세 write 가
                # 각각 커밋하는데 하나의 except 로 받으면, 2·3번째가 락에
                # 걸렸을 때 `_db_fail` 의 "아무것도 바뀌지 않았다"가 거짓이
                # 된다 — 값 항목은 이미 저장된 뒤다. 이 모듈은 같은 함정을
                # 후속 생성(handle_handoff)·세션 기록(add_session)에서 이미
                # 두 번 막았고, 여기만 그 계약을 안 따르고 있었다.
                try:
                    proj_ok = tracker.set_issue_projects(
                        conn, iid, form.get("project_ids") or [])
                    # 마일스톤 연결은 **프로젝트 연결 교체 뒤에** 검증한다(이슈
                    # #36) — 순서를 뒤집으면 같은 제출에서 방금 켠 프로젝트의
                    # 마일스톤이 "연결 안 된 프로젝트"로 반려된다.
                    ms_ok = tracker.set_issue_milestones(
                        conn, iid, form.get("milestone_ids") or [])
                except sqlite3.Error as e:
                    link_err = e
                tracker.team_gained(conn, iid, team_was)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if unblocked:
        # 연결 실패(link_err)·제목 공백(blank_title) 여부와 무관하게 emit
        # 한다 — 그 둘은 값·연결 항목의 문제이지, 이미 커밋된 state="done"
        # 전이 자체는 그대로 성립했다(handle_close_api 의 "알림은 부가
        # 기능" 논거와 같다).
        _emit_unblocked(unblocked, iid)
    if not saved:
        # 반환값을 버리면 C1 과 **같은 증상이 다른 트리거로** 재현된다: 다른
        # 세션(cron·Claude·다른 탭)이 그 사이 이슈를 지웠거나 값이 허용 목록
        # 밖이면 아무것도 저장되지 않는데, 302 는 성공과 구분되지 않는다.
        return 200, ui.page(
            "이슈",
            ui.alert("저장하지 못했다",
                     "이 이슈가 없거나 값이 허용 목록 밖이다.",
                     "다른 세션이 지웠을 수 있다 — 목록에서 확인해라.")
            + _back_card(iid),
            active="/issues"), ""
    if blank_title:
        return 200, ui.page(
            "이슈",
            ui.alert("제목은 비울 수 없다", "이전 제목을 그대로 두었다.",
                     "나머지 항목은 저장했다.")
            + _back_card(iid),
            active="/issues"), ""
    if link_err is not None:
        # 연결 write 가 DB 오류로 죽은 경우(락 경합 등). 값 항목은 이미
        # 커밋된 뒤라 "아무것도 바뀌지 않았다"(_db_fail)로 접으면 거짓이다
        # (독립 리뷰 I3). 어디까지 됐는지를 그대로 말한다.
        return 200, ui.page(
            "이슈",
            ui.alert("연결은 저장하지 못했다",
                     str(link_err) or link_err.__class__.__name__,
                     "제목·상태 같은 값 항목은 저장했다. 프로젝트·일정 연결은 "
                     "일부만 바뀌었을 수 있으니 상세에서 지금 상태를 확인해라.")
            + _back_card(iid),
            active="/issues"), ""
    if not (proj_ok and ms_ok):
        # 조작 폼(비십진·없는 id)·동시 삭제 경합이 여기 온다 — 302 성공으로
        # 접으면 연결이 안 바뀐 것을 아무도 모른다(blank_title 과 같은 계열).
        #
        # **두 실패를 한 알림에 합친다**(독립 리뷰 I2): 예전엔 proj 실패가
        # 먼저 return 해 같은 제출의 일정 실패를 한 글자도 안 냈고, 그러면서
        # "나머지 항목은 저장했다"고 말했다 — 방금 고친 문구 결함과 정확히
        # 같은 계열이 한 분기 위에 있었다.
        #
        # 일정 쪽엔 **"이전 상태 그대로"라고 말하지 않는다**(리뷰 I1, 실측으로
        # 거짓): 앞선 set_issue_projects 가 이미 커밋하며 어긋난 일정 연결을
        # 프룬했을 수 있다(세 write 가 각각 독립 트랜잭션이라 롤백이 없다).
        what = " · ".join(name for name, ok in
                          (("프로젝트", proj_ok), ("일정", ms_ok)) if not ok)
        why = ("고른 값이 올바르지 않아 그 연결 저장을 통째로 건너뛰었다"
               " — 값이 바뀐 사이 다른 세션이 지웠을 수도 있다.")
        return 200, ui.page(
            "이슈",
            ui.alert(f"{what} 연결은 저장하지 못했다", why,
                     "값 항목은 저장했다. 프로젝트 연결을 바꾸면서 함께 풀린 "
                     "일정이 있을 수 있으니 상세에서 지금 상태를 확인해라.")
            + _back_card(iid),
            active="/issues"), ""
    # stay 는 '저장하고 계속' 버튼(이슈 #64 1항) — 목록이 아니라 이 이슈로
    # 되돌아간다. 실패 갈래(위 alert 들)는 이미 화면을 직접 내므로 여기까지
    # 오지 않는다: 성공했을 때만 머무를 곳이 있다.
    if _f(form, "stay") == "1":
        return 200, "", detail_loc(iid, back, edit=True)
    return 200, "", back


CLOSED_AS = {"완료": "완료로 닫았다", "절단": "절단으로 닫았다", "인계": "인계로 닫았다"}      # `tracker.END_KINDS` → 화면 글
WHY_MAX = 300                  # 「안 하고 닫기」 까닭 글자 상한
CLOSE_LOG_TAIL = "] 화면에서 닫음"           # 앞은 `[` 과 종료 유형 — `_current_handoff` 가 취소 줄과 짝을 짓는다
UNDO_LOG = "[닫기 취소] 화면에서 되돌림"


def _last_close(conn, iid):
    """마지막 닫기 사건 번호(글), 마지막이 다시 열기거나 없으면 "". 닫은 시각(`done_at`)을 안 쓰는 까닭: 팀 이슈는 동기화가
    그 칸을 서버 값으로 덮어, 닫고 몇 초 뒤의 취소가 남의 닫기로 보인다. 이 사건 표는 이 관제소만 쓴다."""
    r = conn.execute("SELECT id, kind FROM session_event WHERE issue_id=? AND kind IN ('close','reopen')"
                     " ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    return str(r["id"]) if r is not None and r["kind"] == "close" else ""


def _state_json(code, ok, said, **more):
    """상태 폼의 `fmt=json` 답 — (코드, 글, "")."""
    return code, json.dumps({"ok": ok, "said": said, **more}, ensure_ascii=False), ""


def _state_refused(iid, as_json, code, title, why, fix="", **more):
    """아무것도 안 바꾼 까닭 한 벌 — JSON 이면 `{"ok": false, "said"}`(`more` 가 더해진다), 아니면 경고 화면(`fix` 는 거기에만 서는
    다음 할 일)."""
    if as_json:
        return _state_json(code, False, f"{title} — {why}", **more)
    back = "" if code == 404 else _back_card(iid)
    return code, ui.page("이슈", ui.alert(title, why, fix) + back, active="/issues"), ""


def _state_stale(iid, as_json, row, to):
    """그새 다른 곳에서 바뀌었다(409). 지금 무엇인지 말한다. JSON 답의 `now` 는 `{"vals": {"state"}, "word", "same"}` 이고 `same` 은
    바꾸려던 상태 `to` 가 이미 지금 상태인가다(이슈 #20621)."""
    if row is None:
        return _state_refused(iid, as_json, 404, "없는 이슈다", "그새 지워졌을 수 있다. 아무것도 바꾸지 않았다.")
    now = tracker.STATE_LABEL.get(row["state"], row["state"])
    return _state_refused(iid, as_json, 409, "그새 바뀌었다", f"지금은 「{now}」다. 아무것도 바꾸지 않았다.",
                          now={"vals": {"state": row["state"]}, "word": now, "same": row["state"] == to})


def _state_session_refusal(iid, as_json, was, to, route, closing):
    """세션이 부른 상태 폼의 거절(보류 걸기, 사람 완료 길) — 사람이면 None. 다른 거절보다 늘 먼저 본다."""
    if why := _session_hold_refusal(iid, was, to):
        return _state_json(409, False, why) if as_json else _hold_refused_page(iid, why)
    refused = _session_close_refusal(iid, route) if closing else None
    if refused is not None and as_json:
        return _state_json(409, False, f"세션은 이 길로 이슈를 닫지 못한다 — issue-close {iid} 를 쓴다")
    return refused


def handle_state(iid, form):
    """POST /issues/<id>/state — 상태 한 칸.

    `state` 만 오면(행 메뉴, 목록, 달력) 성공도 실패도 `back` 으로 302 다. 진단의 닫기는 칸을 더 싣는다(이슈 #20018 판 3).

    - `end` 는 종료 유형(`tracker.END_KINDS`), `was` 는 화면을 그릴 때의 상태다. 모르는 종료 유형은 400, 그새 바뀐 상태와
      이미 닫힌 이슈를 또 닫는 것은 409 이고 아무것도 안 쓴다. `end` 로 닫으면 로그 「[완료] 화면에서 닫음」이 함께 남는다.
    - `withdraw=1`(「안 함」 제안 카드의 「안 하고 닫기」, 이슈 #20619)이면 「절단」으로 닫으면서 답 안 한 결정을 함께 거두고 「[결정 폐기]」 줄을
      남긴다 — 두면 결정 화면과 배지가 이미 접은 이슈를 계속 쫓는다. 이슈 조정자가 맡는 이슈는 409 다(판정 칸과 같은 규칙).
    - `fmt=json` 이면 `{"ok", "said", "undo"}` 로 답한다. `undo` 는 `end` 로 닫을 때만 있고, 그대로 되보낼 폼 칸이다(`_undo_close`).
      `undo_any=1`(설정 시트, 이슈 #2309)이면 닫기가 아닌 전이에도 `undo` 가 있다. 새 상태를 `was` 로 실어 그새 바뀐 상태는 안 덮고,
      `exact=1` 로 보류를 푸는 것을 진행으로 바꿔 읽지 않는다(`tracker.released_state`) — 앞 상태 그대로 돌아간다. 다시 연 것을
      되돌리는 닫기는 앞 완료 시각(`done_at`)도 싣는다 — 오래전에 끝난 일이 오늘 끝난 일로 서지 않고, 선행 해제 알림도 다시 안 나간다.
      거절은 `{"ok": false, "said"}`, 그새 바뀐 것(409)은 지금 값 `now` 가 붙는다(`_state_stale`). 판 밖 등록 경고가 서면
      `{"ok": false, "page": true, "asks"}` — 화면이 같은 폼을 보통으로 보내 경고 화면을 거친다(`_register_ask_gate`)."""
    if _f(form, "undo") == "1":
        return _undo_close(iid, form)
    back = safe_back(_f(form, "back"))
    new_state = _f(form, "state")
    end = _f(form, "end")
    as_json = _f(form, "fmt") == "json"
    done_at = _f(form, "done_at")
    why = " ".join(_f(form, "why").split())[:WHY_MAX] if end == "절단" else ""      # 안 하고 닫는 까닭 한 줄(이슈 #20442 판단 27)
    withdraw = end == "절단" and _f(form, "withdraw") == "1"
    if _f(form, "stay") == "1":      # 닫고도 이 이슈에 머문다 — 「안 하고 닫기」는 닫힌 이슈 화면에서 까닭과 보낸 사람 답을 본다
        back = detail_loc(iid, back)
    checked = as_json or "end" in form or "was" in form
    unblocked, undo, said = [], None, ""
    try:
        conn = tracker.connect()
        try:
            prev = tracker.get(conn, iid)
            prev_state = prev["state"] if prev is not None else None
            refused = _state_session_refusal(iid, as_json, prev_state, new_state, "상태 폼(/issues/<N>/state)",
                                             new_state == "done" and prev_state not in (None, "done"))
            if refused is not None:
                return refused
            if checked:
                if prev is None:
                    return _state_stale(iid, as_json, None, new_state)
                if new_state not in tracker.STATES:
                    return _state_refused(iid, as_json, 400, "모르는 상태다", "아무것도 바꾸지 않았다.")
                if "end" in form and (end not in tracker.END_KINDS or new_state != "done"):
                    return _state_refused(iid, as_json, 400, "끝난 방식이 맞지 않다",
                                          "닫을 때 완료·절단·인계 가운데 하나를 고른다. 아무것도 바꾸지 않았다.")
                if done_at and (not end or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", done_at) or done_at > tracker._now()):
                    return _state_refused(iid, as_json, 400, "되돌릴 값이 맞지 않다", "아무것도 바꾸지 않았다.")
                if _f(form, "was", prev_state) != prev_state or new_state == prev_state == "done":
                    return _state_stale(iid, as_json, prev, new_state)
                if withdraw and (coord.is_coord(prev) or coord.parent_coord(conn, iid, prev) is not None):
                    return _state_refused(iid, as_json, 409, "닫지 않았다", "이슈 조정자가 맡는 이슈다. 닫기는 이슈 조정자가 한다.")
            if new_state == "done":
                warn = _register_ask_gate(conn, iid, form, "state", as_json)
                if warn is not None:
                    return warn
            if new_state == "open" and prev_state == "hold" and _f(form, "exact") != "1":
                new_state = tracker.released_state(conn, iid)
            if not checked:
                ok = tracker.update(conn, iid, state=new_state)
            else:
                # 읽은 뒤 바뀐 것까지 조건부 쓰기가 막는다. 상태와 로그는 한 트랜잭션이다 — 하나만 남지 않는다.
                ok = tracker.update(conn, iid, state=new_state, expect={"state": prev_state}, commit=False,
                                    **({"end_kind": end} if end else {}))
                if not ok:
                    return _state_stale(iid, as_json, tracker.get(conn, iid), new_state)
                if end:       # 까닭(`why`, 「안 하고 닫기」)이 있으면 그 글이 닫기 줄이다 — 닫기와 한 트랜잭션이고 취소할 줄이 아니라 `undo` 는 없다
                    tracker.add_log(conn, iid, f"[{end}] {why}" if why else f"[{end}{CLOSE_LOG_TAIL}", commit=False)
                if withdraw:      # 답 안 한 결정을 함께 거둔다 — `expect_state` 가 그새 온 답을 안 덮는다(`steward` 의 닫기와 같다)
                    gone = sum(tracker.set_decision_state(conn, e["id"], "dropped", expect_state="open", commit=False)
                               for e in tracker.unanswered_decisions(conn, iid))
                    if gone:
                        tracker.add_log(conn, iid, f"[결정 폐기] 「안 하고 닫기」 — 미응답 {gone}건", commit=False)
                if done_at:
                    conn.execute("UPDATE issue SET done_at=? WHERE id=?", (done_at, iid))
                if new_state == "done":
                    said = CLOSED_AS.get(end, "닫았다")
                    dropped = [t for t in (prev["tags"] or "").split(",") if t in tracker.WAIT_TAGS_DROPPED_ON_DONE]
                    if end and not why:      # 종료 유형 없이 닫으면 로그 줄이 없어 취소 줄이 짝을 잃는다
                        undo = {"undo": "1", "state": prev_state, "tags": ",".join(dropped),
                                "rank": "" if prev["rank"] is None else str(prev["rank"]),
                                "closed": _last_close(conn, iid), "as": end,
                                "resv": prev["resv_at"], "resv_cond": prev["resv_cond"],
                                # 닫기가 비운 다시 챙길 날(이슈 #20147) — 그냥 보관의 날짜는 닫혀도 남아 싣지 않는다
                                "rc_until": (prev["archived_until"] or "") if prev["wait_since"] else "",
                                "rc_since": prev["wait_since"], "rc_note": prev["wait_note"]}
                elif prev_state == "hold" and _f(form, "state") == "open":
                    said = f"보류를 풀었다 — {STATE_TO[new_state]} 갔다"
                else:
                    said = f"{STATE_TO[new_state]} 바꿨다"
                if _f(form, "undo_any") == "1" and new_state not in ("done", prev_state):
                    undo = ({"state": "done", "end": prev["end_kind"] or "완료", "was": new_state, "done_at": prev["done_at"] or ""}
                            if prev_state == "done"
                            else {"state": prev_state, "was": new_state, "exact": "1"})
                conn.commit()
            if ok:
                import sessionlist  # 함수 안 — 순환 회피(이슈 #20004 설계 2.4, 쓰기 뒤 세션 목록 캐시 비우기)
                sessionlist.drop_list_cache(keep=True)     # 다시 모일 때까지 옛 세션 칸 — 목록이 밀리지 않게(이슈 #20314)
            # 선행 해제 재료(이슈 #192 Task 5) — done 전이일 때만, 그리고
            # update **성공 뒤**에 모은다(handle_close_api 와 같은 순서
            # 논거). 수집 실패는 [] 로 접고 전이 자체는 그대로 살린다 —
            # 알림이 상태 전이를 볼모로 잡지 않는다.
            if new_state == "done" and ok and not done_at:
                try:
                    unblocked = tracker.done_facts(conn, iid).unblocked
                except sqlite3.Error:
                    unblocked = []
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _state_db_fail(e, as_json)
    if unblocked:
        _emit_unblocked(unblocked, iid)
    if as_json:
        return _state_json(200, True, said, undo=undo, state=new_state)      # 지금 상태 — 같은 쪽 다른 폼의 `was` 를 맞춘다(web/diag.js)
    return 200, "", back


def _state_db_fail(e, as_json):
    if as_json:
        return _state_json(500, False, f"저장하지 못했다 — 아무것도 바뀌지 않았다({str(e) or e.__class__.__name__})")
    return _db_fail(e)


def _undo_close(iid, form):
    """상태 폼의 `undo=1` — 방금 닫은 것을 취소한다(이슈 #20018 판 3). 칸은 닫기 답의 `undo` 그대로다: `state` 닫기 전 상태,
    `tags` 닫을 때 떨어진 태그, `rank` 닫기 전 순위, `closed` 닫기 사건 번호(`_last_close`),
    `as` 그때 고른 끝난 방식, `resv`·`resv_cond` 닫을 때 비운 장부 없는 예약, `rc_until`·`rc_since`·`rc_note` 닫을 때 비운 다시 챙길
    날(이슈 #20147 — 지난 날짜도 그대로 되살리고 「다시 챙길 날 되돌림」 줄은 안 남긴다. 취소 줄 하나다)(빈 칸은 폼에서 빠진다). 방식까지 보는 까닭: 팀 동기화는
    닫기 사건을 안 남겨, 팀원이 다시 열고 다르게 닫은 것을 사건 번호만으로는 못 가른다(같은 방식으로 다시 닫은 것은 못 가른다).

    이슈가 아직 그 닫기로 닫혀 있을 때만 되살린다(아니면 409). 화면이 보낸 값이라 다시 거른다 — 모르는 상태나
    순위, 날짜 꼴이 아닌 예약은 400, 닫기가 떼는 태그(`tracker.WAIT_TAGS_DROPPED_ON_DONE`) 밖의 것은 버린다. 닫은 뒤 붙은 태그와 새로 매긴 순위는 남는다.
    종료 유형은 `tracker.update` 가 비운다 — 닫기 전 이슈에는 종료 유형이 없다."""
    back = safe_back(_f(form, "back"))
    as_json = _f(form, "fmt") == "json"
    to, rank, closed, resv = _f(form, "state"), _f(form, "rank"), _f(form, "closed"), _f(form, "resv")
    rc_until, rc_since = _f(form, "rc_until"), _f(form, "rc_since")
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            refused = _state_session_refusal(iid, as_json, row["state"] if row is not None else None, to,
                                             "닫기 취소(/issues/<N>/state undo=1)", True)
            if refused is not None:
                return refused
            if (to not in tracker.STATES or to == "done" or not closed
                    or not re.fullmatch(r"(-?[0-9]{1,9})?", rank) or (resv and not tracker._is_day(resv))
                    or (rc_until and not (tracker._is_day(rc_until) and tracker._is_day(rc_since)))):
                return _state_refused(iid, as_json, 400, "취소할 값이 맞지 않다", "아무것도 바꾸지 않았다.")
            # 쓰기 잠금을 쥐고 다시 읽는다 — 닫기 사건과 지금 태그를 본 뒤 쓸 때까지 남이 못 바꾼다. 한 트랜잭션인 까닭은
            # 하나 더다: 「사람이 띄울 판」 표식 없이 열린 순간이 있으면 승인 대기열이 그 이슈를 집는다.
            conn.execute("BEGIN IMMEDIATE")
            row = tracker.get(conn, iid)
            if row is None or row["state"] != "done" or _last_close(conn, iid) != closed or row["end_kind"] != _f(form, "as"):
                conn.rollback()
                return _state_stale(iid, as_json, row, to)
            tags = [t.strip() for t in _f(form, "tags").split(",")]
            tags = [row["tags"] or ""] + [t for t in tags if t in tracker.WAIT_TAGS_DROPPED_ON_DONE]
            # 기한은 지금 값 그대로 함께 싣는다 — 닫기 취소는 다시 열기가 아니라, 매주 하는 일의 「다시 열면 오늘부터」
            # (`tracker.update`, 이슈 #20152 판 3)가 끝낸 차례를 되세우거나 안 끝낸 지난 차례를 지우면 안 된다. 같은 호출의 기한이 이긴다.
            tracker.update(conn, iid, state=to, tags=",".join(tags), due=row["due"], commit=False)
            if rank:
                conn.execute("UPDATE issue SET rank=? WHERE id=? AND rank IS NULL", (int(rank), iid))
            if resv:
                tracker.resv_set(conn, iid, resv, resvact.clean_cond(_f(form, "resv_cond")), commit=False)
            if rc_until:
                tracker.recheck_restore(conn, iid, rc_until, rc_since, _f(form, "rc_note"), log=False, commit=False)
            tracker.add_log(conn, iid, UNDO_LOG, commit=False)
            conn.commit()
            import sessionlist  # 함수 안 — handle_state 와 같은 이유
            sessionlist.drop_list_cache(keep=True)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _state_db_fail(e, as_json)
    if as_json:
        return _state_json(200, True, f"닫기를 취소했다 — {STATE_TO[to]} 돌아갔다", undo=None, state=to)
    return 200, "", back


# 사이드바 설정 블록이 한 칸씩 저장하는 칸(이슈 #1080). 편집 폼만 고치는 칸(제목, 본문, 요청자,
# 채널, 예상 판수, 오늘로 올리기, 지원 URL, 일정 연결)은 여기 없다 — 사이드바에 칸이 없다.
SIDE_SET_FIELDS = ("state", "prio", "size", "kind", "maint", "owner", "tags",
                   "due", "promised")


# 설정 칸 이름 → 알림이 부르는 이름(이슈 #2309). `milestones` 는 프로젝트를 빼며 함께 걷힌 일정 연결이라 따로 부르지 않는다.
SIDE_SET_WORD = {"state": "상태", "prio": "우선순위", "size": "크기", "kind": "부류", "maint": "유지보수 표기", "owner": "담당",
                 "assignee": "팀 담당", "tags": "태그", "due": "마감", "promised": "약속일", "projects": "프로젝트"}
SIDE_LINK_KEY = {"projects": "project_ids", "milestones": "milestone_ids"}      # 여러 값 칸의 폼 이름


def _side_vals(conn, row, names):
    """설정 칸의 지금 값 — {이름: 폼에 실을 글}. 빈 칸은 "", 연결은 번호를 쉼표로 이은 글이다."""
    links = {"projects": tracker.projects_of_issue, "milestones": tracker.milestones_of_issue}
    return {n: ",".join(str(i) for i in sorted(x["id"] for x in links[n](conn, row["id"]))) if n in links
            else "" if row[n] is None else str(row[n]) for n in names}


def _side_word(conn, iid, name, val):
    """설정 칸 값의 화면 글 — 「높음」, 「M 하루」, 「없음」."""
    if name == "projects":
        return ", ".join(p["name"] for p in tracker.projects_of_issue(conn, iid)) or "없음"
    if name == "size":
        return f"{val} {tracker.SIZE_LABEL.get(val, '?')}" if val else "미지정"
    if name == "maint":
        return "유지보수" if val == "1" else "일반"
    label = {"state": tracker.STATE_LABEL, "prio": tracker.PRIO_LABEL, "kind": tracker.KIND_LABEL, "owner": tracker.owner_labels(conn)}.get(name)
    return label.get(val, val) if label else val.replace(",", ", ") or "없음"


def _side_saved(conn, iid, prev, before, undoing):
    """설정 한 칸 저장의 JSON 답(이슈 #2309) — 바뀐 칸과 새 값을 말하고, 그대로 되보낼 `undo` 를 싣는다.

    `undo` 는 앞 값과 이번에 쓴 값(`was`, 이름별 JSON 글)이다. 되돌릴 때 지금 값이 `was` 와 다르면 그새 남이 바꾼 것이라 안 덮는다
    (상태 폼의 `was` 와 같은 뜻). 상태는 여기서 되돌리지 않는다 — 닫기가 떼는 태그와 순위까지 되살리는 `/state` 가 맡는다."""
    row = tracker.get(conn, iid)
    after = _side_vals(conn, row, before)
    changed = [n for n in before if before[n] != after[n]]
    if not changed:
        return _state_json(200, True, "바뀐 것이 없다", undo=None)
    said = ", ".join(f"{repo_state.josa(SIDE_SET_WORD[n], '을', '를')} {repo_state.josa(_side_word(conn, iid, n, after[n]), '으로', '로')}"
                     for n in changed if n in SIDE_SET_WORD)
    # 못 지킬 되돌리기는 내밀지 않는다 — 한 번 정한 크기는 못 비우고(`tracker.update`), 꺼진 팀 사람은 담당이 못 된다.
    keep = [n for n in changed if n != "state" and not (n == "size" and not before[n])
            and not (n == "assignee" and _assignee_refusal(conn, iid, before[n]))]
    if "owner" in keep and "assignee" in before and not after["assignee"] and "assignee" not in keep and not _assignee_refusal(conn, iid, ""):
        keep.append("assignee")      # 비어 있던 팀 담당도 이름을 대야, 담당을 되돌리는 저장이 그 칸을 새로 채우지 않는다(`tracker.update`)
    undo = None
    if keep and not undoing:
        undo = {"set": ",".join(keep), **{SIDE_LINK_KEY.get(n, n): before[n] for n in keep},
                "was": json.dumps({n: after[n] for n in keep}, ensure_ascii=False)}
        if "owner" in keep and prev["owner_hint"] and not row["owner_hint"]:
            undo["hint"] = prev["owner_hint"]           # 담당을 정하면 제안이 지워진다
    return _state_json(200, True, f"{said or '연결을'} {'되돌렸다' if undoing else '바꿨다'}", undo=undo)


def _side_guard(form, key):
    """견줄 값(`was` 되돌리기, `seen` 첫 저장) — 이름별 JSON 글. 없으면 None, 꼴이 틀리면 ValueError."""
    if key not in form:
        return None
    got = json.loads(_f(form, key))
    if (not isinstance(got, dict) or not got or set(got) - (set(SIDE_SET_WORD) | set(SIDE_LINK_KEY)) or "state" in got
            or not all(isinstance(v, str) for v in got.values())):
        raise ValueError(key)
    return got


def _side_stale(conn, iid, row, guard, wanted):
    """`guard`(화면이 아는 값)가 지금과 다르면 409 답, 같으면 None. `now` 는 `{"vals": {이름: 값}, "word", "same"}` 이고
    `same` 은 바꾸려던 값(`wanted`, 이름별)이 이미 지금 값인가다(이슈 #20621)."""
    now = _side_vals(conn, row, guard)
    if now == guard:
        return None
    import issue_vals     # 함수 안 — 순환(`_tail_row` 와 같다)
    # 부류와 유지보수 표기는 화면에서 한 값이라 따로 이으면 「일반 · 일반」이 된다. 마감과 약속일은 둘 다 날짜라 이름을 단다
    named = [n for n in guard if n in SIDE_SET_WORD]
    word = (issue_vals.word(row, "kind") if {"kind", "maint"} & set(guard)
            else " · ".join((f"{SIDE_SET_WORD[n]} " if len(named) > 1 else "") + _side_word(conn, iid, n, now[n]) for n in named))
    moved = [f"{SIDE_SET_WORD[n]} 「{_side_word(conn, iid, n, now[n])}」" for n in guard if n in SIDE_SET_WORD and now[n] != guard[n]]
    return _state_refused(iid, True, 409, "그새 바뀌었다",
                          (f"지금은 {', '.join(moved)}이다. " if moved else "") + "아무것도 바꾸지 않았다.",
                          now={"vals": now, "word": word, "same": _side_vals(conn, row, wanted) == wanted})


def _side_wanted(fields, pids):
    """바꾸려던 값을 `_side_vals` 꼴로 — `tracker.update` 가 고쳐 담는 칸(태그, 유지보수 표기)은 같게 고친다."""
    want = {n: tracker.norm_tags(v) if n == "tags" else ("1" if v in ("1", "on") else "0") if n == "maint" else v
            for n, v in fields.items()}
    if pids is not None:
        want["projects"] = ",".join(sorted({p.strip() for p in pids}, key=lambda p: (len(p), p)))
    return want


@tracker.manual_entry
def handle_set(iid, form):
    """POST /issues/<id>/set — 사이드바 설정 블록의 한 칸 저장(이슈 #1080).

    **폼이 `set` 으로 이름 댄 칸만 쓴다.** 편집 저장(`handle_update`)은 폼의 전 칸을 늘 다시 쓰는
    계약이라 한 칸짜리 폼으로 부르면 안 실린 제목·본문·태그가 빈 값으로 덮인다. 칸 자신의 키로
    「실렸다」를 가르지 않는 것은 브라우저 POST 가 빈 칸을 안 보내서다 — 그러면 마감·태그·담당을
    비울 수 없다. 이름 댄 칸이 빠졌으면 비운 것이다(`""`). 필수 칸(상태, 우선순위, 부류)의 빈 값은
    `tracker.update` 가 허용 목록에서 거절해 화면으로 알린다. 프로젝트 연결(`set=projects`)은 체크를
    다 풀면 전부 해제다. 완료 전이는 `handle_state` 처럼 선행 해제 알림을 낸다.

    `fmt=json`(설정 시트, 이슈 #2309)이면 `{"ok", "said", "undo"}` 로 답한다(`_side_saved`). 거절은 `{"ok": false, "said"}`, 판 밖 등록
    경고가 서면 `{"ok": false, "page": true, "asks"}` 다(`_register_ask_gate`). 이 길에서는 `set`·`project_ids`·`milestone_ids` 를
    쉼표로 이어 실어도 되고, `undo` 를 되보낸 것(`was`)이나 화면이 그릴 때의 값(`seen`)이 실리면 지금 값과 견주어 그새 바뀌었으면
    409 로 아무것도 안 쓴다(`_side_stale`). `seen` 은 되돌리기로 세지 않는다 — 답에 `undo` 가 그대로 있다. 둘이 함께 오면 400."""
    back = safe_back(_f(form, "back"))
    as_json = _f(form, "fmt") == "json"
    names, pids, mids = (form.get(k) or [] for k in ("set", "project_ids", "milestone_ids"))
    was = seen = None
    if as_json:
        names, pids, mids = ([x for v in vs for x in v.split(",") if x] for vs in (names, pids, mids))
        try:
            was, seen = _side_guard(form, "was"), _side_guard(form, "seen")
        except ValueError:
            return _state_refused(iid, True, 400, "견줄 값이 맞지 않다", "아무것도 바꾸지 않았다.")
        if was is not None and seen is not None:
            return _state_refused(iid, True, 400, "견줄 값이 맞지 않다", "아무것도 바꾸지 않았다.")
    fields = {k: _f(form, k) for k in SIDE_SET_FIELDS if k in names}
    with_projects = "projects" in names
    if "assignee" in names:
        fields["assignee"] = _f(form, "assignee").strip()      # 팀 담당(이슈 #2294 판 C 3.9) — 아래에서 거르기
    if not fields and not with_projects:
        return _state_refused(iid, as_json, 400, "바꿀 칸이 없다", "폼에 저장할 칸이 실리지 않았다.")
    unblocked = []
    saved = proj_ok = True
    answer = None
    try:
        conn = tracker.connect()
        try:
            if as_json:
                # 앞 값, 쓴 값, 되돌릴 때 견줄 값을 남이 사이에 못 바꾼다(`_undo_close` 와 같다). 프로젝트 연결은 쓰면서 커밋한다
                conn.execute("BEGIN IMMEDIATE")
            prev = tracker.get(conn, iid)
            if prev is None:
                return (_state_stale(iid, True, None, "") if as_json
                        else (404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues"), ""))
            guard = was if was is not None else seen
            if guard is not None:
                stale = _side_stale(conn, iid, prev, guard, _side_wanted(fields, pids if with_projects else None))
                if stale is not None:
                    return stale
            if why := _session_hold_refusal(iid, prev["state"], fields.get("state")):
                return _state_json(409, False, why) if as_json else _hold_refused_page(iid, why)
            if "assignee" in fields:
                why = _assignee_refusal(conn, iid, fields["assignee"])
                if why:
                    return _state_refused(iid, as_json, 400, "담당을 바꾸지 않았다", why, "켜진 팀 사람이나 「없음」을 골라라.")
            team_was = tracker.team_was(conn, iid)
            if fields.get("state") == "done":
                if prev["state"] != "done":
                    refused = _state_session_refusal(iid, as_json, prev["state"], "done", "사이드바 설정(/issues/<N>/set)", True)
                    if refused is not None:
                        return refused
                warn = _register_ask_gate(conn, iid, form, "set", as_json)
                if warn is not None:
                    return warn
            if fields.get("state") == "open" and prev["state"] == "hold":
                fields["state"] = tracker.released_state(conn, iid)
            if as_json:
                # 담당을 정하면 빈 팀 담당이 함께 채워지고(`tracker.update`), 프로젝트를 빼면 그 일정 연결이 함께 걷힌다 — 같이 견준다
                before = _side_vals(conn, prev, [*fields, *(["assignee"] if "owner" in fields and "assignee" not in fields else []),
                                                 *(SIDE_LINK_KEY if with_projects else ())])
            if fields:
                saved = tracker.update(conn, iid, commit=not as_json, **fields)
                if (saved and fields.get("state") == "done"
                        and prev["state"] != "done"):
                    try:
                        unblocked = tracker.done_facts(conn, iid).unblocked
                    except sqlite3.Error:
                        unblocked = []
            if with_projects and saved:
                proj_ok = tracker.set_issue_projects(conn, iid, pids)
                if proj_ok and was is not None and "milestones" in names:
                    # 되돌리기만 일정 연결을 싣는다. 그새 지워진 일정은 뺀다 — 하나라도 없으면 통째로 안 쓴다.
                    there = {str(m["id"]) for m in tracker.milestones_for_issue_form(conn, iid)}
                    tracker.set_issue_milestones(conn, iid, [m for m in mids if m in there])
            if as_json and saved and proj_ok:
                answer = _side_saved(conn, iid, prev, before, was is not None)
                conn.commit()
                if was is not None and _f(form, "hint") and fields.get("owner") == "":
                    tracker.set_owner_hint(conn, iid, _f(form, "hint"))      # 모르는 제안 값은 그쪽이 거절한다
            tracker.team_gained(conn, iid, team_was)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _state_db_fail(e, as_json)
    if unblocked:
        _emit_unblocked(unblocked, iid)
    if not (saved and proj_ok):
        return _state_refused(
            iid, as_json, 400 if as_json else 200, "저장하지 못했다",
            "값이 허용 목록 밖이거나 고를 수 없는 프로젝트다"
            " — 그새 이슈가 지워졌거나 이미 정해진 담당일 수도 있다.",
            "다른 칸은 그대로다 — 상세에서 다시 골라라.")
    import sessionlist  # 함수 안 — handle_state 와 같은 이유
    sessionlist.drop_list_cache()
    return answer if as_json else (200, "", detail_loc(iid, back))


def handle_next(iid, form):
    """[다음으로](이슈 #35) — 전역 rank 최상위 부여(tracker.make_next).
    실패(부재·done·hold)는 302 가 아니라 화면으로 낸다 — 접으면 안 바뀐
    순서가 성공처럼 보인다(handle_update 반환값 계약과 같은 논거)."""
    back = safe_back(_f(form, "back"))
    try:
        conn = tracker.connect()
        try:
            ok = tracker.make_next(conn, iid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if not ok:
        return 200, ui.page(
            "이슈",
            ui.alert("다음으로 지정 못 함", "없는 이슈거나 완료·보류 상태다.",
                     "완료·보류는 '다음'이 아니다 — 상태를 먼저 되돌려라.")
            + _back_card(iid),
            active="/issues"), ""
    return 200, "", back


def _move_deps(conn, iid):
    """인계로 닫힌 #iid 를 기다리던 이슈의 선행을 받은 이슈로 옮기고(`handdep.move`, 이슈 #20539) 닫기 응답에 붙일 줄을 낸다(없으면
    ""). 닫힘의 부가 기능이라 실패는 journal 한 줄로 접는다 — 배치 tick 의 `handdep.sweep` 이 다시 본다."""
    try:
        return "".join(f"\ndep-moved: #{w} 의 선행 #{iid} → #{to}"
                       + ("" if fate == handdep.OPEN else " — 받은 이슈가 이미 착지했거나 끝나 저절로 뜨지 않는다")
                       for w, to, fate in handdep.move(conn, iid))
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 선행 옮기기 실패(#{iid} 닫힘): {_exc_line(e)}", file=sys.stderr, flush=True)
        return ""


UNBLOCK_LAUNCH_HEAD = "[선행 해제 발사]"


def _emit_unblocked(unblocked, by_iid):
    """선행 전부 해제 알림 — 닫힘의 부가 기능이라 실패는 삼킨다(chain_done
    관용). 재료는 호출자가 conn 살아 있을 때 모아 넘긴다.

    알림 전에 머지 없이 닫힌 선행 뒤의 `wait:merge` 대기자를 띄운다(`_wake_unblocked`, 이슈 #1763) — 띄운 이슈는
    알림 본문이 그 사실을 말한다. 그 실패도 닫기를 막지 않고 journal 에 한 줄만 남긴다."""
    try:
        with tracker.unattended():          # 사람이 누른 것은 선행을 닫는 것이지 대기자를 띄우는 것이 아니다
            woke = _wake_unblocked(by_iid, {uid for uid, _ in unblocked})
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 선행 해제 발사 실패(#{by_iid} 닫힘): {_exc_line(e)}", file=sys.stderr, flush=True)
        woke = set()
    for uid, utitle in unblocked:
        try:
            notify.emit("dep_unblocked", f"선행 해제: #{uid} {utitle}",
                        body=f"#{by_iid} 완료로 선행이 전부 풀렸다"
                        + (" — 세션을 띄웠다" if uid in woke else ""),
                        url=f"{OPS_SVC_BASE}/issues/{uid}", issue_id=uid,
                        tags=["hourglass_flowing_sand"],
                        dedup=f"unblocked:{uid}:{by_iid}")
        except Exception:  # noqa: BLE001
            pass


def _unlanded_reqs(conn, iid):
    """그 이슈의 머지 요청 가운데 아직 착지하지 않은 것(`MERGE_OPEN_STATES`, 해소 안 된 failed)의 행 목록(이슈 #1763).
    해소 판정은 같은 브랜치의 행 전부로 만든다 — `unlanded_merge_warning` 과 같은 잣대다."""
    import merge_queue  # 함수 안 — merge_queue → batch → issues 순환
    mine = tracker.merge_reqs_for(conn, iid)
    if not mine:
        return []
    branches = sorted({r["branch"] for r in mine})
    peers = [dict(r) for r in conn.execute(
        f"SELECT * FROM merge_request WHERE branch IN ({','.join('?' * len(branches))})", branches)]
    sup = merge_queue.superseded_fn(peers)
    return [r for r in mine if r["state"] in tracker.MERGE_OPEN_STATES
            or (r["state"] == "failed" and not sup(r))]


def _wake_unblocked(by_iid, uids):
    """머지 없이 닫힌 선행 `by_iid` 가 마지막 선행이던 `wait:merge` 대기자를 띄운다(이슈 #1763). 띄운 이슈 번호 set.

    `wait:merge` 대기자는 선행의 머지 착지(`batch.resume_on_merge`)가 깨운다. 그런데 조사·점검처럼 코드 없이 닫히는
    선행은 머지가 없어 깨울 사건이 오지 않는다 — 대기자가 사람 손을 기다리며 굳는다. 그래서 **머지 요청이 한 건도
    없고 「완료」로 닫힌** 선행의 닫힘만 깨울 사건으로 본다.

    - 머지 요청이 있으면(열렸든 착지했든 실패했든) 아무것도 안 한다: 열린 요청은 착지가 깨우고, 착지한 요청은 이미
      깨웠고(그때 미완 선행이 남아 보류였으면 그 선행의 닫힘이나 머지가 다시 고른다), 실패·취소한 요청은 코드가 들어오지
      않은 판이다.
    - 「인계」·「절단」으로 닫힌 선행은 일이 후속으로 넘어갔거나 덜 끝난 판이다 — 띄우면 후속의 코드 없이 뜬다. 띄우지 않고 그
      까닭을 남긴다(사람이 띄울 차례). 받은 이슈를 아는 인계는 닫기가 선행을 그리로 먼저 옮겨(`handdep.move`, 이슈 #20539)
      여기 안 온다. 옛 닫기 경로의 빈 값은 완료로 본다.
    - 대기자의 다른 확정 선행이 닫혔지만 머지가 아직 착지하지 않았으면(`_unlanded_reqs` — 머지 큐에 올리고 바로 닫는
      것이 보통 흐름이다) 띄우지 않는다. 태그를 두니 그 머지가 착지할 때 머지 재개가 띄운다. 여기서 띄우면 태그가 떨어져
      그 착지가 이 대기자를 건너뛰고, 세션은 그 코드가 없는 기준에서 일한다(머지 전 리뷰 Important 1).
    - 한 닫힘이 띄우는 수는 머지 재개와 같은 상한(`batch.PUSH_RESUME_MAX`)까지다. 넘친 것은 태그를 두고 로그를 남긴다.

    고르는 것은 `batch.merge_waiters` 가 머지 재개와 같은 잣대(발사 문 `by="event"`·보관·남은 확정 선행·`--wait`
    대기·요건·남의 담당)로 한다. 그 가운데 이번 닫힘으로 선행이 전부 풀린 이슈(`uids`)만 본다 — 자식(parent_id)
    대기자는 `issue-followup --wait-merge` 가 머지 요청 뒤에만 걸리므로 이 갈래에 닿지 않는다. 막힌 대기자는 그
    사유를 로그 한 줄로 남기고 태그를 둔다. 표식 없는 이슈는 지금처럼 알림만 받는다."""
    import batch     # 지연 import — batch 가 issues 를 함수 안에서 부른다(순환 없음)
    if not uids:
        return set()
    woke = set()
    conn = tracker.connect()
    try:
        if tracker.merge_reqs_for(conn, by_iid):
            return woke
        head = f"[선행 해제 발사 안 함] #{by_iid} 완료(머지 없음)"
        waiting, held = batch.merge_waiters(conn, by_iid)
        end = (tracker.get(conn, by_iid) or {"end_kind": ""})["end_kind"] or "완료"
        if end != "완료":
            for r in waiting + held:
                if r["id"] in uids:
                    tracker.add_log(conn, r["id"], f"[선행 해제 발사 안 함] #{by_iid} 이 「{end}」로 닫혔다 — 일이 넘어갔거나"
                                                   " 덜 끝난 판이라 띄우지 않는다(태그 유지, 사람이 띄울 차례)")
            conn.commit()
            return woke
        for r in held:
            if r["id"] in uids and not sessguard.waits(r["hold_why"]):
                tracker.add_log(conn, r["id"], f"{head} — {r['hold_why']} — 띄우지 않는다(태그 유지)")
        fired = 0
        for r in waiting + [r for r in held if sessguard.waits(r["hold_why"])]:     # 뒤엣것은 띄울 차례인데 PC 가 닿지 않는다(이슈 #20676)
            uid = r["id"]
            if uid not in uids:
                continue
            others = [x[0] for x in conn.execute(
                "SELECT dep_id FROM issue_dep WHERE issue_id=? AND proposed=0 AND dep_id<>? ORDER BY dep_id",
                (uid, by_iid))]
            pending = [(d, q) for d in others for q in _unlanded_reqs(conn, d)]
            if pending:
                d, q = pending[0]
                tracker.add_log(conn, uid, f"{head} — #{d} 의 머지(큐 {q['id']} {q['state']})가 아직 착지하지 않았다"
                                           " — 그 착지가 띄운다(태그 유지)")
                continue
            opts = batch._merge_resume_opts(conn, uid, by_iid)
            how = {"why": "선행 해제 발사", "kind": ROUND_RESUME, "auto_next": bool(opts.get("auto_next"))}
            if far := r.get("hold_why"):
                tracker.add_log(conn, uid, f"[선행 해제 발사 보류] #{by_iid} 완료 — {far} — 태그 유지{_park_pc(conn, uid, far, opts, **how)}")
                continue
            if fired >= batch.PUSH_RESUME_MAX:
                tracker.add_log(conn, uid, f"{head} — 한 닫힘이 띄우는 상한 {batch.PUSH_RESUME_MAX}건을 넘었다"
                                           " — 띄우지 않는다(태그 유지, 발사는 관제소에서)")
                continue
            fired += 1
            began = tracker._now()
            line = _auto_launch(conn, uid, opts, auto_next=bool(opts.get("auto_next")),
                                why="선행 해제 발사", by="event", kind=ROUND_RESUME)
            if line.startswith("launched"):
                woke.add(uid)
                tracker.claim_issue_tag(conn, uid, batch.WAIT_MERGE_TAG)
                tracker.add_log(conn, uid, f"{UNBLOCK_LAUNCH_HEAD} #{by_iid} 완료 — {line}")
            elif (held_why := _held_in(conn, uid, line)) is not None:
                tracker.add_log(conn, uid, f"[선행 해제 발사 보류] #{by_iid} 완료 — {held_why} — 태그 유지"
                                           + _park_pc(conn, uid, held_why, opts, at=began, **how))
            else:
                tracker.add_log(conn, uid, f"[선행 해제 발사 실패] #{by_iid} 완료 — {line[:150]}"
                                           " (태그 유지, 발사는 관제소에서)")
        conn.commit()
    finally:
        conn.close()
    return woke


def _record_coord_event(conn, iid, kind, text_of):
    """조각이면 조정자 우편에 사건을 남기고 콘솔을 찌른다(이슈 #841 spec 8절) — 닫기 API 와 결정
    로그, 발견 줄이 함께 쓴다. `text_of` 는 사건 본문을 짓는 함수다(짓다가 나는 예외도 여기서 받는다).

    실패는 본 동작(닫기·로그 저장)을 막지 않는다. 다만 조용히 삼키지 않고 journal(stderr)에 한 줄을
    남긴다 — 머지 워커(`merge_worker._coord_after`)와 같은 꼴이다. 안 남기면 조각 사건이 흔적 없이
    사라져 조정자가 그 조각을 영영 모른다."""
    try:
        if coord.record_event(conn, iid, kind, text_of()):
            coord.poke()
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 조정 사건 기록 실패(#{iid}): {_exc_line(e)}", file=sys.stderr,
              flush=True)


def _record_finding_events(conn, iid, text):
    """조정 이슈 `iid` 에 남긴 로그 글의 `[조각 #N 발견] <요지>` 줄을 그 조각의 발견 사건으로 남긴다
    (이슈 #841) — 조각 세션은 `issue-followup` 을 어느 갈래로도 못 써서(`handle_handoff_api`, 이슈 #883)
    판 밖 발견, 머지를 기다릴 잔여, 합격선 안에서 끝내지 못한 일을 이 줄로 남기는데, 사건이 아니면 조정자에게
    닿는 길이 없다. 줄마다 사건 하나다(찌르기도 사건마다).

    N 이 이 조정 이슈의 조각(`coord.parent_coord`)일 때만 사건이고, 그 밖(조정 이슈가 아닌 이슈, 다른 조정
    이슈의 조각, 조각이 아닌 번호, 없는 번호)은 로그뿐이다. 조정 이슈 판정은 줄 루프 밖에서 한 번 한다. 요지가
    비면 「(요지 없음)」이다 — 줄 맨 앞의 머리만 읽고 여러 줄 요지는 첫 줄만 싣는다(글 전체는 로그에 남는다).

    이미 저장한 로그를 막지 않는다 — 판정 중의 오류도 `_record_coord_event` 처럼 journal 에 한 줄만 남긴다."""
    found = []
    for line in text.split("\n"):
        m = coord.FINDING_RE.match(line)
        if m:
            found.append((int(m.group(1)), m.group(2).strip() or "(요지 없음)"))
    if not found:
        return
    try:
        if not coord.is_coord(tracker.get(conn, iid)):
            return
        mine = [(n, gist) for n, gist in found if coord.parent_coord(conn, n) == iid]
    except Exception as e:  # noqa: BLE001
        print(f"[issues] 조정 사건 기록 실패(#{iid}): {_exc_line(e)}", file=sys.stderr,
              flush=True)
        return
    for n, gist in mine:
        _record_coord_event(conn, n, "finding", lambda g=gist: g)


def handle_keep_session_api(iid, bg):
    """POST /api/issues/<N>/keep-session?bg=<id8> — 살려 둠(열린 결정 4, 하위 설계 2 의 6절). (코드, 응답 사전).

    그 이슈에 기록된 세션 행의 `keep` 칸을 켠다 — 자동 정리(`batch.sweep_finished`)가 이 칸을 보고 비켜 간다. 앞서
    닫기가 넣어 둔 늦춘 멈춤(`stop` 일, 아직 `queued`)도 `cancelled` 로 돌린다 — 옛 표식 파일이 이미 걸린 정지
    예약을 끄던 것(이슈 #692)과 같은 약속이다. 기록에 없는 세션이면 409(아무것도 안 바꾼다)."""
    if not claude_run.is_bg_id(bg):
        return 400, {"error": "bg id 꼴이 아니다"}
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, {"error": f"없는 이슈다: #{iid}"}
            kept, cancelled = _keep_session(conn, iid, bg)
            if not kept:
                return 409, {"error": f"세션 {bg} 은 #{iid} 에 기록돼 있지 않다 — 살려 둠을 켜지 않았다"}
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {"error": f"저장하지 못했다: {e}"}
    return 200, {"ok": True, "kept": bg, "cancelled": cancelled}


def _keep_session(conn, iid, bg):
    """살려 둠의 DB 알맹이 — (켰나, 취소한 멈춤 일 id 목록). 그 이슈의 세션 행 `keep` 칸을 켜고, 그 세션을 겨눈 늦춘
    멈춤(`stop` 일, 아직 `queued`)을 `cancelled` 로 돌린다. 기록에 없는 세션이면 (False, []) 이고 아무것도 안 바꾼다.

    `handle_keep_session_api`(세션 CLI 의 `--keep-session`)와 기술지원 시작(`fieldstart.start`, 이슈 #2022 — 발사 직후
    관제소가 켠다), 조수(`keep_if_secretary`)가 같이 부른다. 권한 검사는 부르는 쪽 몫이다. `sqlite3.Error` 는 올린다."""
    cur = conn.execute("UPDATE issue_session SET keep=1 WHERE issue_id=? AND bg_id=?", (iid, bg))
    conn.commit()
    if cur.rowcount == 0:
        return False, []
    cancelled = []
    for r in conn.execute("SELECT id, payload FROM work WHERE kind='stop' AND state='queued'"
                          " AND issue_id=? ORDER BY id", (iid,)).fetchall():
        try:
            target = (json.loads(r["payload"] or "{}") or {}).get("bg_id")
        except (ValueError, AttributeError):
            target = None
        if target == bg and work.cancel(conn, r["id"], by="keep-session"):
            cancelled.append(r["id"])
    return True, cancelled


def keep_if_secretary(conn, iid, row, bg):
    """조수 이슈면 막 뜬 세션 `bg` 의 살려 둠을 켠다(이슈 #20111) → 켰나. 조수 이슈가 아니면 거짓이고 아무것도 안 한다.

    세션 행을 남긴 직후에 부른다. 예외를 올리지 않는다 — 세션은 이미 떠서, 올리면 부른 쪽이 발사 실패로 읽는다. 못 켰으면
    이슈 기록에 까닭 한 줄이 남는다(안 켜진 조수는 배치 정리가 멈춘다)."""
    if not secretary_ledger.is_secretary(row):
        return False
    try:
        if _keep_session(conn, iid, bg)[0]:
            return True
        why = "세션 행이 없다"
    except sqlite3.Error as e:
        why = str(e) or e.__class__.__name__
    try:
        tracker.add_log(conn, iid, f"[조수] 세션 {bg} 의 살려 둠을 켜지 못했다 — {why}")
    except sqlite3.Error:
        pass
    return False


# 닫기 경고가 세는 머지 요청(이슈 #2006 판 2) — 저절로는 착지하지 않는 둘이다: failed 와 워커가 보류 사유를 단
# approved(`merge_queue.is_held`). waiting·running·평이한 approved 는 큐가 알아서 민다 — 등록 직후 닫는 보통
# 흐름(등록이 곧 인계)마다 경고하면 소음이 된다. failed 는 같은 브랜치의 더 늦은 요청이 머지돼 해소된 것
# (`merge_queue.superseded_fn`)이면 뺀다 — 화면·API 의 종결 판정(`merge_queue.is_closed`)과 같은 잣대다.
UNLANDED_WARN_MAX = 5


def unlanded_merge_warning(conn, iid, bin_):
    """그 이슈의 머지 요청 가운데 착지 안 한 것이 있으면 줄바꿈 + `warn:` 한 줄, 없으면 빈 문자열(이슈 #2006 판 2).

    **게이트가 아니라 경고다** — 닫기는 착지가 아니다. 브랜치가 머지되지 않은 채 이슈를 닫아 커밋이 gc 전까지만
    남았던 실측이 있다. 머지 큐 등록 직후 닫는 흐름이 흔해(등록이 곧 인계) 거절하면 정상 닫기가 막힌다 — 그래서
    상태만 되비추고 확인 명령을 준다. 큐가 알아서 미는 요청(waiting·running·평이한 approved)은 세지 않는다. 해소 판정은 같은 브랜치의 행 전부로 만든다(`superseded_fn` 은 필터한 행으로
    만들면 해소가 안 보인다 — 다른 이슈로 다시 등록돼 머지된 브랜치도 해소다)."""
    import merge_queue  # 함수 안 — merge_queue → batch → issues 순환
    mine = tracker.merge_reqs_for(conn, iid)
    if not mine:
        return ""
    branches = sorted({r["branch"] for r in mine})
    marks = ",".join("?" * len(branches))
    peers = [dict(r) for r in conn.execute(
        f"SELECT * FROM merge_request WHERE branch IN ({marks})", branches)]
    sup = merge_queue.superseded_fn(peers)
    left = [r for r in mine if not merge_queue.is_closed(r, sup)
            and (r["state"] == "failed" or (r["state"] == "approved" and merge_queue.real_hold(dict(r))))]
    if not left:
        return ""
    items = "; ".join(f'큐 {r["id"]} {r["branch"]} → {r["base"]} {r["state"]}'
                      for r in left[:UNLANDED_WARN_MAX])
    if len(left) > UNLANDED_WARN_MAX:
        items += f"; 외 {len(left) - UNLANDED_WARN_MAX}건"
    return (f"\nwarn: 저절로는 착지하지 않을 머지 요청 {len(left)}건이 남은 채 닫았다({items}) — 닫기는 착지가 아니다. "
            f"`{bin_}/merge-status --issue {iid}` 로 머지됐는지 확인하고, 실패면 고쳐 다시 등록해라 "
            "— 머지되지 않은 브랜치의 커밋은 gc 전까지만 남는다. 종료 보고에 적어라")


TEMP_UNREAD_REFUSAL = "안 읽은 사람 말이 있다 — 읽고 이어 한 뒤 닫아라"


def _temp_unread(conn, iid):
    """임시 조수 이슈 `iid` 에 그 세션들이 아직 안 읽은 사람 말의 수(판 3) — 세션마다 `secretary._texts` 로 센다(큐에 남은
    글·끝난 뒤 보내기로 들고 있는 글)."""
    import secretary    # 함수 안 — secretary 가 이 모듈을 부른다(순환)
    bgs = dict.fromkeys(s["bg_id"] for s in tracker.sessions_for(conn, iid) if s["bg_id"])
    return sum(secretary._texts(conn, iid, bg)[0] for bg in bgs)


def _recv_refusal(conn, iid, row, to, end):
    """`issue-close --to <N>`(이슈 #20414) 거절문 — 통과면 빈 글. 인계로 닫는(또는 이미 인계로 닫힌) 이슈만, 받는 번호는
    자기 아닌 있는 이슈(`issue_task`)여야 한다. `--to 사람`(이슈 #20416)은 번호 없이 사람 몫으로 넘긴 인계다."""
    if not to.isdecimal() and to != donefacts.HUMAN_WORD:
        return (f"--to 는 받은 이슈 번호다(사람 몫으로 넘겼으면 「{donefacts.HUMAN_WORD}」): {to!r} — "
                f"#{iid} 에 아무것도 바꾸지 않았다")
    kind = row["end_kind"] if row["state"] == "done" else end
    if kind != "인계":
        return f"--to(받은 이슈)는 --end 인계 와만 쓴다 — #{iid} 에 아무것도 바꾸지 않았다"
    if to == donefacts.HUMAN_WORD:
        return ""
    if int(to) == int(iid):
        return f"--to 가 자기 자신이다(#{iid}) — 일을 받은 다른 이슈 번호를 준다"
    if conn.execute("SELECT 1 FROM issue_task WHERE id=?", (int(to),)).fetchone() is None:
        return f"받은 이슈 #{to} 가 없다 — #{iid} 에 아무것도 바꾸지 않았다"
    return ""


def handle_close_api(iid, note, no_report="", drop_decisions="", end="", stop="", to=""):
    """POST /issues/<id>/close — 발사된 세션이 "다 했다"고 말하는 자리(이슈 #25 3항).
    (code, 평문). 화면이 아니라 CLI(`bin/issue-close`)가 부르는 계약이라 평문이다.

    폼 핸들러가 아니라 별도 진입점을 둔 이유: 세션은 브라우저가 아니라 셸에서
    말한다. `/issues/<id>/state` 를 재사용하면 폼 토큰·back·302 를 흉내 내야
    하고, 그 흉내가 곧 사람 화면 계약에 대한 의존이 된다.

    **리포트 게이트(이슈 #37 누락 사후):** 열린 이슈를 닫는 호출은 결과 리포트가
    한 건이라도 붙어 있어야 통과한다. 프롬프트 지시만으로는 세션이 복불복으로
    빠뜨린다(#36·#37 이 2연속 누락 실측) — 스킬·프롬프트는 방법을 알려 주고,
    통과는 여기서 기계로 정한다. 리포트가 어울리지 않는 작은 작업은
    no_report="<사유>" 로 지나가되 사유가 `[리포트 생략]` 로그로 남는다.
    이미 done 인 이슈의 재호출(재시도)은 게이트를 타지 않는다 — 첫 호출이
    통과한 재시도를 막으면 멱등 계약이 깨진다. 사람 화면의 상태 변경 폼·후속
    등록(close_parent)은 이 경로가 아니라서 게이트 밖이다(사람은 리포트 없이
    닫을 수 있어야 한다). 그 사람 길을 세션이 `bin/console post` 로 부르면 게이트를
    통째로 건너뛰므로 거기서 세션 호출만 거절한다(`_session_close_refusal`, 이슈 #1491). **회차별 강제는 안 한다**(독립 리뷰 I2 기록) —
    기준은 이슈 평생의 리포트 유무라, 재개된 이슈의 2회차 세션은 1회차
    리포트만으로 통과한다. 회차 강제가 필요해지면 "마지막 open 전이 이후
    생성된 리포트" 로 좁히는 방향인데, 그 전이 시각을 지금은 추적하지 않아
    별개 판이다.

    **결정 승계 게이트(이슈 #107 2항):** 미응답 `[결정 필요]` 로그가 남은 열린
    이슈는 ① 열린 후속(자식)이 있으면 결정을 그 로그로 이월하고 닫고 ② 없으면
    409 로 거절한다(리포트 게이트와 같은 형태 — 탈출구는 drop_decisions 사유).
    조정 이슈는 열린 자식이 있어도 ② 다(이슈 #883) — 그 자식은 조각이라, 조정자에게
    묻던 결정이 조각 결정함으로 옮겨 가면 사람이 답해도 조정자에게 닿지 않는다.
    판정 기준은 tracker.unanswered_decisions(사람 로그 관례) 참조.
    **거절문은 그 이슈에서 실제로 되는 길만 안내한다** — 이슈 종류로 갈린다.
    합격선 구획이 있는 이슈(이슈 #494 A1)는 `issue-followup` 이 자식을 안 만들고
    같은 이슈에 이어붙으므로, 종전 안내("후속을 등록하고 다시 닫아라")를 그대로
    따르면 같은 409 가 되풀이된다(2026-09-10 실측) — issue-answer · `issue-wait-decision` ·
    drop_decisions 셋을 안내한다(`--outside` 자식은 판 밖 후속이라 결정 이월을 안 받는다, 이슈
    #1799). 조각(부모가 조정 이슈, 이슈 #883)은
    `issue-followup` 을 어느 갈래로도 못 쓰고(`handle_handoff_api` 가 409 로
    거절한다) 조정 이슈 자신도 못 쓰므로(현재 조정자의 호출은 조정자 칸 409 —
    넘기는 길은 `coord-handover` 하나다) 둘은 합격선 유무와 무관하게 후속 이월 길을 빼고 issue-answer ·
    `issue-wait-decision` · drop_decisions 셋만 안내한다. 그 밖(조각도 조정 이슈도
    아닌, 합격선 없는 일반 이슈)은 종전 안내 그대로다. 어느 갈래든 drop_decisions
    안내는 `--end` 까지 싣고, 조정 이슈 갈래는 `--keep-session` 도 싣는다. `--end` 가
    빠지면 그대로 따른 호출이 아래 종료 유형 게이트에서 409 를 한 번 더 받고, 조정
    이슈를 닫는 쪽은 조정자 자신이라 `--keep-session` 이 빠지면 `bin/issue-close` 가
    그 세션을 120초 뒤 멈춘다(조각은 제 조각을 닫은 조각 세션이 멈추는 것이 맞아
    안 싣는다).

    **종료 유형 게이트(이슈 #703):** 열린 이슈를 닫는 호출은 `end` 가
    `tracker.END_KINDS`(완료·절단·인계) 중 하나여야 한다 — 글로벌 룰 "종료는
    완료·절단·인계 셋뿐이고 절단은 미완이 아니다" 를 기계로 강제한 것이다.
    리포트·결정 게이트와 같은 자리(둘 다 지난 뒤, 실제 전이 직전)에 서고
    같은 형태(409 + 전체 경로 명령 셋)로 거절한다. **유예 기간이 없다** —
    거절문 자체가 이행 안내라, 이 게이트를 켜는 커밋이 세션에게 `--end` 를
    알려 주는 프롬프트·스킬 수정과 한 커밋인 이유가 이것이다. 이미 done 인
    이슈의 재시도는 리포트·결정 게이트와 같은 이유로 이 게이트도 안 탄다.

    **합격선 되비추기(이슈 #494 A3):** 합격선 구획이 있는 열린 이슈를 닫으면
    응답에 `scope-check:` 한 줄로 합격선 앞자락(SCOPE_ECHO_MAX 자)을 되비추고 `[합격선 종료]` 로그를
    남긴다. **게이트가 아니다** — 합격선은 자유 텍스트라 충족 여부를 기계가 못
    재고, 근거 플래그를 요구하면 검증이 아니라 도장 찍기가 된다. 남기는 것은
    "기계가 안 쟀다"는 사실이다.

    응답 계약(호출자가 파싱한다 — 줄은 접두어로 식별하고 순서·추가 줄에
    기대지 않는다):
        closed #<id> — <url>
        scope-check: 이 판의 합격선이었다… (합격선 구획이 있었을 때만)
        decisions-carried: <n>건 → #<kid>   (이월이 있었을 때만)
        warn: 저절로는 착지하지 않을 머지 요청 …  (failed·보류 approved 머지 요청이 있을 때만, `unlanded_merge_warning`)
        bg: <id8> <id8> …          (없으면 이 줄 자체가 없다)
        driver: <이름>              (`stop` 의 세션이 Claude 가 아닐 때만, `driver.reply_line`)
    두 번째 줄은 그 이슈에 기록된 세션 id 들이다 — 호출자가 자기 자신을 정리할
    때 쓴다. 서버가 대신 죽이지 않는 것은 **부르는 쪽이 곧 그 세션**이라, 응답을
    받기 전에 끊기면 성공했는지도 모르게 되기 때문이다.

    **사슬 완주 알림(스펙 2026-08-17 D):** 이 닫기로 사슬(부모·후속 전부)에
    미완 이슈가 하나도 안 남고, 그 사슬 어딘가에 notify=1 발사가 있었으면
    알림으로 "🏁 사슬 완주"를 쏜다. 둘 중 하나라도 아니면 발행 자체가 없다 —
    사슬이 아직 열려 있는 중간 닫기, 아무도 opt-in 하지 않은 사슬은 조용하다.
    발행 실패는 무시한다(notify.emit() 이 이미 예외를 삼키지만, 그 계약이
    바뀌어도 알림은 부가 기능이라 닫힘 응답을 막으면 안 된다).
    **일 층(이슈 #20134 판 B):** 이 닫기가 막는 것을 닫아 사람이 청한 일(구성원 둘 이상)까지 끝냈으면 완주 대신
    「일 끝남」(`workspan.notify_end`) 하나만 보낸다. 트랙은 다 닫혔는데 일이 아직이면 완주 제목이
    「#N 이슈 닫힘 · 일 아직 — 막는 것 #M」이고 본문은 「일이 끝나면 따로 알린다.」로 시작한다. 일 계산 실패는 삼킨다.

    **늦춘 멈춤(열린 결정 4, 이슈 #1159):** `stop=<id8>` 이 이 이슈에 기록된 세션이면 그 세션의 살려 둠 칸
    (`issue_session.keep`)을 끄고 `stop` 일을 `not_before=지금+120초` 로 넣어 응답에 `stop-work: #<일> <id8>` 한 줄을
    싣는다(못 넣으면 `stop-failed: <id8> <사유>`). 기록에 없는 세션이면 아무것도 넣지 않는다(#494 B6 — 대리·시험
    닫기). 거절문의 CLI 경로는 `cli_bin_for` 다.

    **조수 이슈(이슈 #20111)는 닫지 않는다** — 세션 시작 안내(플러그인 훅)가 붙은 이슈를 `issue-close` 로 마치라고
    말하므로 다른 게이트보다 앞에서 409 로 거절한다. 사람은 화면의 상태 변경으로 닫는다.

    **임시 조수 이슈(판 3)는 안 읽은 사람 말이 있으면 닫지 않는다**(`_temp_unread` — 조수 게이트 옆과 `done` 쓰기 직전 두 번
    잰다). 닫히는 순간 덧붙인 말이 묻히지 않게 한다. 통과하면 조수 이슈(부모)에 `[임시 조수 결과] #<자식> <닫기 글 첫 줄>` 을
    남기고 알림 「임시 조수가 끝냈다」 하나를 낸다(여는 주소 `/secretary/<자식>`). 사슬 완주·다음 판 알림은 그 알림이 대신한다.

    **사람 말의 처리(이슈 #20836):** 처리가 없는 사람 말이 있으면 409 로 거절한다(`said.close_gate`). 이미 끝난 이슈의 다시 닫기와 재해석
    세션의 닫기(발사 기록 `[재해석]` 이 있는 이슈)는 안 막고, 설정 `said.gate` 를 끄면 안 잰다.

    **받은 이슈(이슈 #20414):** `to=<N>` 은 인계로 닫을 때 이미 있는 이슈 #N 이 일을 받았다는 기록이다. `--end 인계` 와만 받고,
    있는 다른 이슈여야 한다(아니면 409). 닫기 줄 끝에 `donefacts.recv_mark`(「(받은 이슈 #N)」)를 붙여 목록이 그 번호를
    후속으로 잇는다 — 없으면 「막힘 · 받은 이슈 모름」이다. 인계로 닫는데 자식도 `[인계]` 줄의 번호도 없으면 막지 않고
    응답에 `warn: 받은 이슈를 모른다 …` 한 줄을 싣는다. 사람에게 넘긴 인계는 `to="사람"` 이고 닫기 줄 끝에 「(사람 몫으로 넘김)」이
    붙는다(이슈 #20416) — 목록은 막힘이 아니라 끝남 행 「사람 몫으로 넘김」으로 세운다. 닫기 앞에 올린 머지 요청이 살아 있으면
    (`donefacts.receivers`) 경고하지 않는다.

    **기다리던 이슈의 선행(이슈 #20539):** 인계면 이 이슈를 선행으로 기다리던 이슈의 선행을 받은 이슈로 옮기고(`_move_deps`,
    닫힌 뒤 `--to` 만 기록하는 호출도) 옮긴 것마다 응답에 `dep-moved: #<기다리던> 의 선행 #<N> → #<받은>` 한 줄을 싣는다."""
    bin_ = cli_bin_for(auth.current())
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            to = (to or "").strip().lstrip("#")
            if to:
                refused = _recv_refusal(conn, iid, row, to, end)
                if refused:
                    return 409, refused
            if row["state"] != "done" and secretary_ledger.is_secretary(row):
                return 409, (f"조수 이슈 #{iid} 는 닫지 않고 늘 열어 둔다 — 세대는 `handoff-relay --ledger {iid}` 로 "
                             "넘긴다. 사람은 이슈 화면에서 닫는다.")
            temp = row["state"] != "done" and secretary_ledger.is_temp(row)
            if temp and _temp_unread(conn, iid):
                return 409, TEMP_UNREAD_REFUSAL
            conclusion = next((ln.strip() for ln in (note or "").splitlines() if ln.strip()), "")
            note = (note or "").strip().replace("\n", " ")
            no_report = (no_report or "").strip().replace("\n", " ")
            drop_decisions = (drop_decisions or "").strip().replace("\n", " ")
            has_report = bool(tracker.reports_for(conn, iid))
            if row["state"] != "done" and not has_report and not no_report:
                return 409, (
                    f"결과 리포트가 한 건도 없다 — #{iid} 를 닫지 않았다.\n"
                    "닫기 전에 리포트를 붙여라(절차는 watchdog:session-report 스킬):\n"
                    f'  {bin_}/issue-report {iid} '
                    '<리포트.html> "<회차 제목>"\n'
                    "리포트가 어울리지 않는 작은 작업이면:\n"
                    f'  {bin_}/issue-close {iid} '
                    '"<요약>" --no-report "<사유>"')
            # 결정 승계 게이트(이슈 #107 2항) — 미응답 [결정 필요] 가 남은 채
            # 닫히면 그 결정은 어느 열린 이슈에도 없이 증발한다(#85·#87 의
            # 세트 신원 결정이 사슬 종료와 함께 사라진 실측). 열린 후속이
            # 있으면 그 로그로 이월하고 닫되, 없으면 리포트 게이트와 같은
            # 자리·같은 형태(409 + 명시 탈출구)로 닫기를 막는다. 조정 이슈는
            # 열린 후속을 찾지 않고 막는다(이슈 #883) — `_open_child` 는 조정
            # 이슈의 열린 조각을 후속으로 집는데, 조정자에게 묻던 결정이 조각
            # 결정함으로 옮겨 가면 사람이 답해도 결정 재개는 그 조각만 보아
            # 조정자에게 안 닿는다. 멈춘 조각을 「그대로 두고 사람이 본다」로
            # 열어 둔 채 조정 이슈를 닫으면 이 자리에 온다.
            pending = (tracker.unanswered_decisions(conn, iid)
                       if row["state"] != "done" else [])
            kid = None
            if pending and not drop_decisions:
                kid = None if coord.is_coord(row) else _open_child(conn, iid)
                if kid is None:
                    # **목록에 상한을 둔다**(리뷰 C1, 이슈 #494 재리뷰). 이 안내문
                    # 뒤에는 `bin/issue-close` 의 본문 상한이 있어, 목록이 길면
                    # 정작 **아래 탈출구 명령이 잘려 나간다** — 잘린 자리에
                    # 문법적으로 그럴듯한 잘못된 명령이 남아 세션이 그대로 따라
                    # 하면 같은 409 를 다시 부른다(없는 것보다 나쁘다). 결정
                    # 건수는 이유를 알려 주는 재료지 전수 목록이 아니다.
                    heads = "\n".join(
                        f'  - {e["at"][:10]}{carried_mark(conn, e)} '
                        f'{e["text"].replace(chr(10), " ")[:120]}'
                        for e in pending[:DECISION_HEADS_MAX])
                    if len(pending) > DECISION_HEADS_MAX:
                        heads += (f'\n  - (외 {len(pending) - DECISION_HEADS_MAX}'
                                  f'건 — 이슈 페이지 참조)')
                    heads += carried_note(conn, pending)
                    # 판 밖 등록 물음은 따로 센다(이슈 #1473) — 답 없이 닫히면 그
                    # 발견은 다시 볼 자리가 없다(9/28 주부터 주마다 6~13줄이 그렇게
                    # 닫혔다). 경고는 이 거절문의 첫 목록 바로 아래다.
                    heads += register_ask_note(pending)
                    if coord.parent_coord(conn, iid, row) or coord.is_coord(row):
                        # **조각과 조정 이슈는 후속 이슈로 이월할 수 없다**(이슈 #883) —
                        # `handle_handoff_api` 가 조각의 `issue-followup` 을 갈래 가리지 않고
                        # 거절하고(#863) 현재 조정자의 호출도 조정자 칸 409 로 거절한다(이슈
                        # #841). 아래 합격선 없는 갈래의 안내(후속 등록)는 둘에게 거절되는 길이라,
                        # 따르면 서버 메시지 둘이 서로 모순된다. 그래서 후속 이월 길을 뺀 셋만
                        # 싣는다 — 후속을 안 권하니 합격선 유무로 가를 까닭이 없는 한 벌이다(합격선
                        # 갈래도 이슈 #1799 부터 후속 이월 길이 없어 같은 셋이다). 열린 자식이 있는 조각은 위
                        # 판정이 그 자식을 잡아 여기 오지 않고(닫은 뒤 그리로 이월한다), 조정
                        # 이슈는 열린 조각이 있어도 여기 온다(위 게이트 주석).
                        # ③ 의 `--keep-session` 은 조정 이슈 갈래에만 붙는다 — 조정 이슈를 닫는 것은
                        # 조정자 자신이고 그 세션이 조정 이슈에 기록돼 있어(`issue-attach`), 빠지면
                        # `bin/issue-close` 가 부른 세션 곧 조정자를 120초 뒤 멈춘다(조정자는 다른 조정
                        # 이슈도 맡는다, 지시문 「마무리」). 조각 세션이 제 조각을 닫으면 멈추는 것이
                        # 맞아 조각 갈래엔 안 붙인다.
                        keep = " --keep-session" if coord.is_coord(row) else ""
                        return 409, (
                            f"미응답 [결정 필요] {len(pending)}건이 남아 있다 — "
                            f"#{iid} 를 닫지 않았다.\n{heads}\n"
                            "이대로 닫으면 결정이 어느 열린 이슈에도 남지 않고 "
                            "증발한다 — 조정 하위 이슈와 조정 이슈는 후속 이슈를 만들 수 "
                            "없어 이월할 길이 없다. 택일:\n"
                            + _choices(
                                None if _page_only(pending) else
                                "사용자가 대화로 답했으면 그 원문을 옮겨 "
                                "적어라(출처가 user-via-session 으로 박제된다 — "
                                "맨 답으로 적으면 사람이 화면에서 누른 것으로 "
                                "기록돼 이력이 거짓말한다):\n"
                                f'     {bin_}/issue-answer '
                                f'{iid}.<번호> <선택지번호> '
                                '--via-session "<사용자 원문>"\n'
                                "     답을 못 받아 기본값으로 진행했으면 번호 "
                                "없이 --session-default 만 쓴다(번호와 못 섞인다 "
                                "— 사람 답이 아니라는 기록이다).",
                                "결정이 아직 사용자 몫이면 닫지 말고 표식을 "
                                "달고 멈춰라 — 사람이 마지막 결정에 답하면 관제소가 "
                                "이 이슈에 세션을 다시 띄운다:\n"
                                f'     {bin_}/issue-wait-decision '
                                f'{iid}',
                                "결정이 더는 유효하지 않으면 사유를 남기고 "
                                "닫아라:\n"
                                f'     {bin_}/issue-close '
                                f'{iid} "<요약>" --drop-decisions "<사유>" '
                                f'--end <완료|절단|인계>{keep}'))
                    if same_issue_track(row["body"]):
                        # 판 장부만 있는 이슈도 이 갈래다(이슈 #1779 D2-3) — 그 후속도 같은 이슈에 잇는다.
                        # **합격선 이슈에서는 종전 ① 안내가 무한 루프다**
                        # (이슈 #494 A1, 실측 2026-09-10). `issue-followup` 을
                        # 그냥 부르면 이어붙이기라 자식이 안 생기고, 다시 닫아도
                        # 같은 409 가 그대로 뜬다. 후속 이월 길은 이 갈래에 없다 —
                        # `--outside` 자식은 판 밖 후속 표식을 받아 `_open_child` 가
                        # 건너뛰고(이슈 #1799, 이 판 결정이 다른 일의 결정함에 묻힌다),
                        # `--wait-merge` 자식은 머지 대기 축이다(결정을 머지 뒤로
                        # 미루는 것은 결정을 답하는 것이 아니다). 그래서 ② 는 조각
                        # 갈래와 같은 길 — 닫지 말고 결정 재개 표식을 달고 멈춘다.
                        # 사람이 답하면 관제소가 이 이슈에 다음 회차를 띄운다.
                        return 409, (
                            f"미응답 [결정 필요] {len(pending)}건이 남아 있다 — "
                            f"#{iid} 를 닫지 않았다.\n{heads}\n"
                            "이 이슈엔 합격선 구획이나 판 장부가 있어 `issue-followup` 은 "
                            "**같은 이슈에 이어붙는다** — 그냥 부르면 이월할 "
                            "자식이 안 생겨 이 거절이 그대로 되풀이된다. "
                            "택일:\n"
                            + _choices(
                                None if _page_only(pending) else
                                "사용자가 대화로 답했으면 그 원문을 옮겨 "
                                "적어라(출처가 user-via-session 으로 박제된다 — "
                                "맨 답으로 적으면 사람이 화면에서 누른 것으로 "
                                "기록돼 이력이 거짓말한다):\n"
                                f'     {bin_}/issue-answer '
                                f'{iid}.<번호> <선택지번호> '
                                '--via-session "<사용자 원문>"\n'
                                "     답을 못 받아 기본값으로 진행했으면 번호 "
                                "없이 --session-default 만 쓴다(번호와 못 섞인다 "
                                "— 사람 답이 아니라는 기록이다).",
                                "결정이 아직 사용자 몫이면 닫지 말고 표식을 "
                                "달고 멈춰라 — 사람이 마지막 결정에 답하면 관제소가 "
                                "이 이슈에 세션을 다시 띄운다:\n"
                                f'     {bin_}/issue-wait-decision '
                                f'{iid}',
                                "결정이 더는 유효하지 않으면 사유를 남기고 "
                                "닫아라:\n"
                                f'     {bin_}/issue-close '
                                f'{iid} "<요약>" --drop-decisions "<사유>" '
                                '--end <완료|절단|인계>'))
                    return 409, (
                        f"미응답 [결정 필요] {len(pending)}건이 남아 있다 — "
                        f"#{iid} 를 닫지 않았다.\n{heads}\n"
                        "이대로 닫으면 결정이 어느 열린 이슈에도 남지 않고 "
                        "증발한다. 택일:\n"
                        "  ① 후속 이슈를 등록하고 다시 닫아라 — 열린 후속이 "
                        "있으면 닫기가 결정을 자동 이월한다:\n"
                        f'     {bin_}/issue-followup '
                        f'{iid} "<후속 제목>" --body-file <잔여.md>\n'
                        "  ② 결정이 더는 유효하지 않으면 사유를 남기고 "
                        "닫아라:\n"
                        f'     {bin_}/issue-close {iid} '
                        '"<요약>" --drop-decisions "<사유>" '
                        '--end <완료|절단|인계>')
                refused = _talk_carry_refusal(conn, iid, kid["id"], pending, bin_)
                if refused:
                    return 409, refused
            if row["state"] != "done":
                refused = _registered_gate(conn, iid, bin_)
                if refused:
                    return 409, refused
                # 판 장부(이슈 #1779) — 남은 판이 있으면 세션 길로 닫지 않는다. 문지기 순서는 미응답 결정 → 등록
                # 물음 → 판 장부다(답 없는 `[판 안 함]` 결정도 결정 거절문에 먼저 걸린다 — 순서를 바꾸지 않는다).
                refused = pan_ledger.close_gate(conn, iid, bin_)
                if refused:
                    return 409, refused
                # 사람 말의 처리(이슈 #20836). 재해석 세션은 그 말을 받은 세션이 아니고 `issue-said` 를 칠 허가도 없다(`reinterpret_allow`) — 막으면
                # 새 번호만 생기고 원 이슈가 열린 채 남는다. 안 적힌 말은 사람 화면이 드러낸다.
                import said    # 함수 안 — said 가 이 모듈을 부른다
                # 사유 글은 아무나 칠 수 있어 발사 기록(`_launch_reinterpret` 의 `[재해석]` 줄)까지 본다.
                redo = (no_report, end) == (REDO_WHY, "인계") and any(e["text"].startswith("[재해석]") for e in tracker.logs(conn, iid))
                refused = "" if redo else said.close_gate(conn, iid, bin_)
                if refused:
                    return 409, refused
            if row["state"] != "done" and end not in tracker.END_KINDS:
                bad = f'"{end}" 는 종료 유형이 아니다.\n' if end else ""
                return 409, (
                    f"{bad}종료 유형(--end)이 없다 — #{iid} 를 닫지 않았다.\n"
                    "셋 중 하나를 골라라. 목록과 마감 브리핑이 이 값으로 갈린다:\n"
                    f'  ① 합격선 안을 다 닫았다:\n'
                    f'     {bin_}/issue-close {iid} '
                    '"<요약>" --end 완료\n'
                    '  ② 합격선 안이지만 여기서 그만두기로 했다 — 미완이 아니다:\n'
                    f'     {bin_}/issue-close {iid} '
                    '"<요약>" --end 절단\n'
                    '  ③ 후속으로 넘겼다:\n'
                    f'     {bin_}/issue-close {iid} '
                    '"<요약>" --end 인계')
            if temp and _temp_unread(conn, iid):
                # 게이트를 지나는 사이(리포트·결정 검사)에 사람이 덧붙였다 — `done` 을 쓰기 직전에 한 번 더 잰다.
                return 409, TEMP_UNREAD_REFUSAL
            if row["state"] != "done" and not tracker.update(conn, iid,
                                                             state="done",
                                                             end_kind=end):
                # update 가 False 면 아무것도 안 바뀐 것이다 — '닫았다'로 답하면
                # 세션은 끝났다고 보고하고 이슈는 열린 채 남는다.
                return 500, f"이슈 상태를 바꾸지 못했다: #{iid}"
            # 로그는 **상태가 바뀐 뒤**에 남긴다 — 순서를 뒤집으면 전이가 실패한
            # 이슈에 `[완료] …` 한 줄만 남아 이력이 거짓말을 한다.
            if note:
                # 종료 유형이 곧 머리다(이슈 #703). 지금까지 `[완료]` 하나로
                # 나가던 자리다 — 절단과 인계가 완료와 한 덩어리로 보이면
                # 마감 브리핑에서 "오늘 다 끝났다" 로 잘못 읽힌다.
                #
                # **`row["end_kind"]` 가 `end` 보다 우선한다**(수리 라운드 1 —
                # 브리프 원안 `end or '완료'` 는 컨트롤러가 실결함으로 확정해
                # 뒤집었다). 재시도(이미 done) 경로는 게이트를 안 타 `end` 가
                # 빈 문자열이거나, 부르는 쪽이 무엇을 보내든 `tracker.update`
                # 자체를 안 타 DB 값이 안 바뀐다 — 그런데 `end` 를 그대로 쓰면
                # 절단으로 닫힌 이슈를 `--end` 없이 다시 닫을 때 로그는
                # `[완료]`, DB 는 `절단` 인 채로 남아 장부가 자기모순을 낸다.
                # `row` 는 이 함수 맨 위에서 읽은 **전이 전** 행이라, 첫 닫기
                # (아직 end_kind 가 빈 문자열)에서는 자연히 `end`(게이트가 이미
                # 검증한 값)로 떨어지고, 재시도에서는 실제 저장값이 이긴다 —
                # 로그는 "이 호출이 뭘 보냈나" 가 아니라 "이 이슈가 실제로
                # 어떻게 닫혔나" 를 말해야 하기 때문이다.
                tracker.add_log(conn, iid,
                                f"[{row['end_kind'] or end or '완료'}] {note}"
                                + (f" {donefacts.recv_mark(to)}" if to else ""))
            elif to:
                tracker.add_log(conn, iid, f"[{row['end_kind'] or end}] {donefacts.recv_mark(to)}")
            recv_warn = ""
            if (row["state"] != "done" and end == "인계" and not to
                    and not donefacts.followups(conn, [int(iid)]).get(int(iid))
                    and not donefacts.receivers(conn, [int(iid)]).get(int(iid))):
                recv_warn = (f"\nwarn: 받은 이슈를 모른다 — #{iid} 는 목록에 「막힘 · 받은 이슈 모름」으로 선다. 이미 있는 이슈로 "
                             f"넘겼으면 받은 이슈를 기록하라: {bin_}/issue-close {iid} --end 인계 --to <번호> · 사람 몫(게시·발송·확인)으로 "
                             f"넘겼으면: {bin_}/issue-close {iid} --end 인계 --to {donefacts.HUMAN_WORD}")
            if no_report and not has_report:
                # 리포트가 실제로 없을 때만 남긴다 — 있는데 사유까지 적으면
                # "생략했다"는 로그가 거짓말이 된다.
                tracker.add_log(conn, iid, f"[리포트 생략] {no_report}")
            temp_note = None
            if temp and row["parent_id"]:
                # 임시 조수의 결과 줄(판 3) — 조수가 다음 턴에 원장으로 옮기고, 조수 대화가 결과 줄로 그린다.
                import secretary    # 함수 안 — secretary 가 이 모듈을 부른다(순환)
                conclusion = conclusion or "결론 없이 닫았다"
                tracker.add_log(conn, row["parent_id"], f"{secretary.RESULT_HEAD} #{iid} {conclusion}")
                temp_note = (iid, conclusion)
            # 조각이면 조정자 우편에 닫힘 사건(이슈 #841 spec 8절). 첫 닫기에서만 —
            # 닫힌 이슈를 다시 닫는 호출이 사건을 또 만들면 조정자가 같은 일을 두 번 센다.
            # 실패는 닫기를 막지 않는다(흔적만 남긴다).
            if row["state"] != "done":
                _record_coord_event(conn, iid, "close",
                                    lambda: coord.close_text(conn, iid, end, note))
            # 합격선 되비추기(이슈 #494 A3) — **게이트가 아니라 경고다.**
            # 합격선은 자유 텍스트라 충족 여부를 기계가 못 잰다. 근거 플래그를
            # 요구하면 그건 검증이 아니라 도장 찍기가 되고(리포트 게이트처럼
            # 기계가 확인할 수 있는 사실이 아니다), 매 닫기에 마찰만 붙는다.
            # 대신 ① 닫기 응답에 합격선 앞자락을 되비춰 사람이 그 자리에서
            # 대조하게 하고 ② 로그로 "기계가 안 쟀다"는 사실을 박제한다 —
            # 스모크에서 #490 이 합격선을 남긴 채 조용히 닫혔던 자리다.
            scope_line = ""
            # 판정은 `has_scope`(BEGIN 만 본다)로 한다 — A1 갈래·이어붙이기
            # 게이트와 **같은 잣대**여야 한다. `scope_section`(짝이 맞아야 값이
            # 난다)으로 가르면 마커가 반쯤 지워진 본문이 이어붙이기 트랙으로는
            # 취급되면서 여기서는 조용히 닫혀, A3 가 없애려던 #490 증상이 그
            # 틈으로 그대로 돌아온다(재리뷰 Minor).
            if row["state"] != "done" and has_scope(row["body"]):
                scope_txt = " ".join(scope_section(row["body"]).split())
                tracker.add_log(
                    conn, iid,
                    "[합격선 종료] 합격선 구획이 있는 채로 닫았다 — 충족 "
                    "여부는 기계가 재지 않았다(근거는 결과 리포트와 "
                    "[완료] 로그).")
                shown = (scope_txt[:SCOPE_ECHO_MAX]
                         + ("…" if len(scope_txt) > SCOPE_ECHO_MAX else "")
                         ) if scope_txt else ("(합격선 구획에서 본문을 못 "
                                             "읽었다 — 비었거나 마커가 깨졌다)")
                scope_line = ("\nscope-check: 이 판의 합격선이었다(충족 "
                              "판정은 기계가 안 했다) — " + shown)
            carried = ""
            if pending and drop_decisions:
                # 로그만 남기고 행 상태를 그대로 두면 닫힌 이슈가 /decisions
                # 대기함·홈 배지에 계속 뜨고, 재오픈 시 닫기 게이트가 다시
                # 409 를 낸다(spec §3.2 dropped 전이, 최종 리뷰 finding 1).
                # 조건부(expect_state="open") — 게이트가 pending 을 읽은
                # 뒤 사람이 답을 달았으면 그 답을 덮어쓰지 않는다.
                # 후속이 팀 이슈면 대화 때의 결정만 거두고 나머지는 넘긴다(이슈 #20544) — 사유가 거두는 것은 넘길 수 없던 것이다
                import plainchat    # 함수 안 — plainchat 이 이 모듈을 부른다
                kid = None if coord.is_coord(row) else _open_child(conn, iid)
                held = {e["id"] for e in plainchat.kept_from(conn, kid["id"], pending)} if kid is not None else set()
                dropped = [e for e in pending if e["id"] in held] or pending
                for e in dropped:
                    tracker.set_decision_state(conn, e["id"], "dropped",
                                               expect_state="open")
                tracker.add_log(conn, iid,
                                f"[결정 폐기] {drop_decisions} — "
                                f"미응답 {len(dropped)}건")
                if len(dropped) < len(pending):
                    carried = f'\ndecisions-carried: {_carry_decisions(conn, iid, kid["id"], [e for e in pending if e not in dropped])}건 → #{kid["id"]}'
                _reg = tracker.register_asks(dropped)
                if _reg:
                    # 폐기로 지나간 등록 물음도 응답에 한 줄 남긴다(이슈 #1473) —
                    # 「그 발견은 등록되지 않은 채 묻혔다」를 부른 쪽이 보고에 옮기게.
                    carried += (f"\nwarn: 판 밖 등록 물음 {len(_reg)}건을 답 없이 "
                                "폐기했다 — 그 발견은 등록되지 않았다. 종료 보고에 적어라.")
            elif pending and kid is not None:
                # 응답값은 **실제로** 옮긴 수다 — 게이트가 읽은 뒤 사람이
                # 답한 행은 안 옮기므로(R22) len(pending) 을 쓰면 실제보다
                # 부풀 수 있다.
                n_carried = _carry_decisions(conn, iid, kid["id"], pending)
                carried = (f'\ndecisions-carried: {n_carried}건 → '
                           f'#{kid["id"]}')
            bgs = [r["bg_id"] for r in tracker.sessions_for(conn, iid)
                   if r["bg_id"]]
            stop_line = ""
            if stop and claude_run.is_bg_id(stop) and stop in bgs:
                # 옛 「살려 둬」를 먼저 걷는다 — 칸이 래치라 안 걷으면 자동 정리가 이 세션을 계속 비켜 간다.
                conn.execute("UPDATE issue_session SET keep=0 WHERE issue_id=? AND bg_id=?", (iid, stop))
                conn.commit()
                try:
                    stop_line = f"\nstop-work: #{dispatch.schedule_stop(conn, stop, issue_id=iid)} {stop}"
                except LookupError as e:
                    stop_line = f"\nstop-failed: {stop} {e}"
            drv_line = driver.reply_line(conn, stop) if claude_run.is_bg_id(stop) else ""
            # 착지 안 한 머지 요청(이슈 #2006 판 2) — 닫힌 뒤에 되비추는 경고다. 거절 갈래는 위에서 이미 끝났다.
            # 이미 닫혔으니 경고를 못 만들어도 닫힘 응답(200)을 깨지 않는다 — 바깥 `except` 의 500 은 「저장 못 했다」다.
            try:
                merge_warn = unlanded_merge_warning(conn, iid, bin_)
            except Exception:   # noqa: BLE001 — 경고 하나가 이미 닫힌 이슈의 200 을 500 으로 바꾸면 안 된다
                merge_warn = ""
            # 완주 판정 재료 — conn 이 살아 있는 블록 안에서 모은다(사슬 걷기·
            # notify 조회 둘 다 SELECT). row 는 sqlite3.Row 라 conn 닫힌 뒤
            # 접근이 필요하면 여기서 빼 둔다(Task 5 브리프 함정 주석).
            # 완주는 트랙으로 잰다(이슈 #1799) — 열린 판 밖 후속(`--outside`)이 부모의 완주 알림을 늦추지 않는다. 알림
            # 게이트(`chain_has_notify`)도 같은 트랙을 본다.
            done_chain = not _track_open_members(conn, iid)
            # 임시 조수는 결과 알림 하나만 낸다 — 조수 이슈가 닫혀 있으면 사슬 완주 알림이 겹친다
            wants_note = done_chain and not temp and tracker.chain_has_notify(conn, iid)
            row_title = row["title"]
            # 일 층(이슈 #20134 판 B 판단 48) — 이 닫기가 막는 것을 닫아 일까지 끝냈으면 「일 끝남」 하나만 보내고(사슬 완주는
            # 안 보낸다), 부모 칸 트랙은 다 닫혔는데 일이 안 끝났으면 사슬 완주 제목에 막는 것을 쓴다. 이름 `work` 는 모듈이라
            # `wk` 다. 계산이 터지면 지금 동작 그대로다.
            try:
                wk = workspan.work_of(conn, iid)
            except Exception:  # noqa: BLE001 — 일 층 하나가 닫힘을 막으면 안 된다
                wk = None
            ends_work = bool(not temp and workspan.wants_end(wk)
                             and any(m["id"] == iid and m["blocking"] for m in wk["members"]))
            work_wait = (wk["blocking"][0] if workspan.is_target(wk) and not wk["end"] and wk["blocking"]
                         else None)                     # 약속(따로 알린다)은 일 끝남 대상에만 — 아니면 지금 완주 그대로
            # 인계면 기다리던 이슈의 선행을 받은 이슈로 먼저 옮긴다(이슈 #20539) — 옮긴 이슈는 아래 해제 재료에 안 든다.
            # 닫힌 이슈에 `--to` 만 기록하는 호출도 여기를 지난다.
            moved_line = _move_deps(conn, iid)
            # 선행 해제 재료(이슈 #192 Task 5) — tracker.update(state="done")
            # **뒤**에 조회한다. 앞이면 iid 자신이 아직 열린 것으로 잡혀
            # unblocked_by_done 이 영영 빈 목록을 낸다.
            unblocked = tracker.done_facts(conn, iid).unblocked
            for uid, _t in unblocked:       # 상자가 닫아 풀린 이슈 — 대기열이나 머지 대기가 나중에 띄운다(이슈 #20637)
                driver.pin_launch(conn, uid)
            # 분할 사슬 진행(이슈 #115 D1 — close 연결): 첫 닫기에서 같은
            # 사슬에 열린 다음 판이 있으면 응답·폰 알림에 안내를 싣고 그 판을
            # 이어발사한다 — 닫는 이슈 발사분의 auto_next 는 안 본다(이슈 #1481).
            # **세션이 이미 붙은 판은 발사하지 않는다** — 등록 시점에 자동
            # 발사된 후속(handoff 경로)을 여기서 또 쏘면 같은 판을 두 세션이
            # 잡는다.
            next_line = next_note = ""
            if row["state"] != "done" and not done_chain and not temp:
                nxt = _next_open_pan(conn, iid)
                if nxt is not None:
                    driver.pin_launch(conn, nxt["id"])      # 여기서 안 떠도 그 대기를 푸는 tick 이 띄운다
                    nxt_has_sess = bool(tracker.sessions_for(conn, nxt["id"]))
                    nxt_wait = _wait_kind(nxt["tags"])   # 'push'|'merge'|''
                    launched = ""
                    sess0 = tracker.sessions_for(conn, iid)
                    last0 = sess0[0] if sess0 else {}
                    # 게이트도 **옵션 승계도** 발사분 기준이다(이슈 #378).
                    # 전체 최신 행(`last0`)이 붙인 세션이면 `attach_session`
                    # 이 발사 파라미터를 하나도 안 채워 전부 스키마 기본값이라,
                    # 그 행을 `_auto_launch` 에 넘기면 후속 회차만 `notify`·
                    # `skip_perms` 가 조용히 꺼지고 model·effort 가 설정
                    # 기본으로 떨어진다(최종 리뷰 Important 2). 그건
                    # `_auto_launch` 머리말이 지목한 바로 그 해다 — "사슬
                    # 중간에 위험 플래그나 알림 opt-in 이 조용히 꺼지면 후속
                    # 회차만 권한 프롬프트에 걸려 고착되거나, 완주해도 알림이
                    # 안 온다". 발사분이 하나도 없으면(`{}`) 종전대로 전체
                    # 최신 행으로 떨어진다 — 좁히기가 없던 승계를 없애지는
                    # 않는다.
                    last_launch0 = tracker.last_launch_session(conn, iid)
                    # 발사 가드(독립 리뷰 C1): ① 세션 없음
                    # ② 대기(push/merge) 아님 ③ open 상태(hold 는 사람이 세운 판).
                    # wait:* 판을 여기서 쏘면 이벤트 **전**에 뜨고(Q1 제1원칙
                    # 위반), 태그는 재개(resume_on_push/merge)가 이벤트 시점에
                    # 떼며 발사하므로 그때 두 번째 세션까지 뜬다 — handoff 의
                    # wait 가드와 같은 원칙이다.
                    # ④ 보관 중이 아님(이슈 #712, 머지 전 리뷰 C2). 보관
                    # 중인 이슈는 `state='open'` 그대로라 위 세 게이트를 전부
                    # 통과한다 — 「#B 는 다음 달에」라고 치워 둔 판이 #A 를
                    # 닫는 순간 세션으로 떠 버렸다.
                    # **`open_chain_members` 를 가려서 고치지 마라** — 그
                    # 함수는 아래 `next:` 안내 줄과 사슬 렌더도 먹이므로,
                    # 거기서 가리면 다음 판이 아예 없는 것처럼 보인다. 여기
                    # 조건절에만 걸어 안내는 살리고 발사만 접는다.
                    # 다시 챙길 날(이슈 #20147 규칙 가)은 날짜가 지나도 잡혀 있다 — 같은 판정(`recheck.held`)을 읽고, 까닭은
                    # 아래 `next-held` 줄이 `recheck.held_why` 로 말한다(보관 글 「기한이 차면 돌아온다」는 거짓이라).
                    nxt_rc = recheck.on(nxt)
                    nxt_arch = recheck.held(nxt, tracker.today_str()) and not nxt_rc
                    # ⑤ 사람이 띄울 판이 아님(이슈 #1481 — 세션이 그렇게 넘겼거나 사람이 예약을 취소했다). `_auto_launch` 도 같은 표식으로
                    # 거절하지만 여기서 먼저 걸러 안 쏜 이유를 응답·알림에 말한다(보관과 같은 까닭) —
                    # 2026-09-18 #670 의 `--no-launch` 후속 #671 을 바로 뒤 `issue-close 670` 이 띄웠다.
                    nxt_manual = tracker.NO_LAUNCH_TAG in (nxt["tags"] or "").split(",")
                    # ⑥ 나머지 까닭(사람 보류·결정 차단·앞날 예약)은 문(`launchgate`)이 말한다(이슈 #20018).
                    nxt_held = "" if nxt_has_sess or nxt_wait or nxt_arch or nxt_manual else (
                        recheck.held_why(nxt, tracker.today_str()) if nxt_rc else
                        launchgate.block(conn, tracker.get(conn, nxt["id"]), by="event") or "")
                    began = ""
                    if (not nxt_has_sess and not nxt_wait and not nxt_arch
                            and not nxt_manual and not nxt_held and nxt["state"] == "open"):
                        began = tracker._now()
                        try:
                            launched = _auto_launch(conn, nxt["id"],
                                                    last_launch0 or last0,
                                                    why="다음 판 이어발사", by="event", kind=ROUND_NEXT)
                        except sqlite3.Error as e:
                            launched = (f"launch-failed: DB 조회 실패({e}) — "
                                        "발사는 관제소에서")
                    nxt_park = "" if nxt["state"] != "open" else _park_pc(
                        conn, nxt["id"], nxt_held or _held_in(conn, nxt["id"], launched), last_launch0 or last0, why="다음 판 이어발사",
                        kind=ROUND_NEXT, at=began)
                    next_line = (f'\nnext: #{nxt["id"]} {nxt["title"]} — '
                                 f'{OPS_SVC_BASE}/issues/{nxt["id"]}'
                                 + _preset_note(tracker.get(conn, nxt["id"])))
                    if nxt_wait and not launched:
                        next_line += (f"\nnext-wait: {nxt_wait} 대기 판 — 발사하지 "
                                      f"않았다({nxt_wait} 감지 시 자동 재개)")
                    if nxt_manual and not launched:
                        next_line += ("\nnext-manual: 사람이 띄울 판이라(hold:no-launch) "
                                      "발사하지 않았다 — 관제소에서 띄운다")
                    if nxt_arch and not launched:
                        # 안 쏜 이유를 말한다 — 조용히 빼면 닫은 세션이
                        # "왜 다음 판이 안 떴지" 를 매번 다시
                        # 푼다(next-wait 과 같은 이유).
                        next_line += (
                            f"\nnext-archived: {nxt['archived_until']} 까지 "
                            "보관 중이라 발사하지 않았다 — 기한이 차면 판정 "
                            "큐로 돌아온다")
                    if nxt_held:
                        next_line += f"\nnext-held: {nxt_held} — 발사하지 않았다{nxt_park}"
                    if launched:
                        next_line += "\n" + launched + nxt_park
                    # 알림 문구 분기(독립 리뷰 I1) — 이미 세션이 붙은 판에
                    # "발사해라"를 말하면 사람이 이중 세션을 만든다.
                    if launched.startswith("launched"):
                        note_body = "이어발사됐다 — 세션이 곧 뜬다"
                    elif nxt_has_sess:
                        note_body = "세션이 이미 붙어 있다 — 추가 발사는 필요 없다"
                    elif nxt_wait:
                        note_body = (f"{nxt_wait} 대기 판이다 — {nxt_wait} "
                                     "감지 시 자동 재개한다")
                    elif nxt_manual:
                        note_body = "사람이 띄울 판이다 — 확인 후 발사해라"
                    elif nxt_arch:
                        # 발사만 접고 이 분기를 안 고치면 `else` 로 떨어져
                        # **폰이 "확인 후 발사해라"로 찌른다**(재리뷰 N1) —
                        # 사람이 그 날짜까지 안 보기로 치운 판을 지금 쏘라고
                        # 미는 꼴이다. 화면에서만 숨고 알림은 그대로면 보관은
                        # 일을 줄이는 대신 늘린다(`remind` 에 같은 판단이 있다).
                        note_body = (f"{nxt['archived_until']} 까지 보관 중이다 "
                                     "— 기한이 차면 판정 큐로 돌아온다")
                    elif nxt_held or nxt_park:
                        note_body = f"{nxt_held or launchgate.held_why(launched)} — 띄우지 않았다{nxt_park}"
                    else:
                        note_body = "이전 판이 닫혔다 — 확인 후 발사해라"
                    next_note = (nxt["id"], nxt["title"], note_body)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    if unblocked:
        _emit_unblocked(unblocked, iid)
    if temp_note:
        # 임시 조수가 끝냈다(판 3, 시안 결정 38) — 본문은 결과 줄과 같은 결론이고 그 대화를 연다.
        try:
            notify.emit("report_done", f"{secretary_ledger.TEMP_NAME}가 끝냈다", body=temp_note[1],
                        url=f"{OPS_SVC_BASE}/secretary/{temp_note[0]}", issue_id=temp_note[0],
                        tags=["white_check_mark"],
                        about="", gist=f"{secretary_ledger.TEMP_NAME}가 일을 끝냈다")
        except Exception:  # noqa: BLE001 — 알림은 닫힘의 부가 기능일 뿐
            pass
    if ends_work:
        # 일 끝남(이슈 #20134 판 B) — 사슬 완주 대신 이것 하나다. 같은 다시 열림 세대는 dedup 이 다시 안 보낸다. 실패는 삼킨다.
        try:
            c = tracker.connect()
            try:
                workspan.notify_end(c, iid)
            finally:
                c.close()
        except Exception:  # noqa: BLE001 — 알림은 닫힘의 부가 기능일 뿐
            pass
    elif wants_note:
        # 알림은 부가 기능 — 발송 실패(발송처 불통 등)가 닫힘 응답을 막으면 안
        # 된다. `notify._dispatch` 가 발송처마다 예외를 삼키고 bool 만 돌려주지만,
        # 그 계약이 바뀌어도 닫힘 절차는 지켜야 하니 여기서도 감싼다.
        # 일이 아직이면(막는 것이 남았다) 제목에 그 막는 것을 쓰고 본문 첫 문장으로 따로 알린다고 말한다(이슈 #20134).
        if work_wait:
            chain_title = f"#{iid} 이슈 닫힘 · 일 아직 — 막는 것 #{work_wait}"
            chain_body = f"{workspan.PENDING_TAIL} {note or '완료'}"
        else:
            chain_title, chain_body = f"🏁 사슬 완주: #{iid} {row_title}", note or "완료"
        try:
            notify.emit("chain_done", chain_title, body=chain_body,
                        url=f"{OPS_SVC_BASE}/issues/{iid}", issue_id=iid,
                        tags=["checkered_flag"])
        except Exception:  # noqa: BLE001 — 완주 알림은 닫힘의 부가 기능일 뿐
            pass
    if next_note:
        # 다음 판 안내(이슈 #115 D1) — 완주 알림과 배타(사슬이 다 닫히면 저
        # 위의 🏁 만 나간다). 발행 실패가 닫힘 응답을 막으면 안 되는 것도 동일.
        nid, ntitle, note_body = next_note
        try:
            notify.emit("next_round", f"▶ 다음 판: #{nid} {ntitle}",
                        body=note_body,
                        url=f"{OPS_SVC_BASE}/issues/{nid}", issue_id=nid,
                        tags=["arrow_forward"])
        except Exception:  # noqa: BLE001
            pass
    out = f"closed #{iid} — {OPS_SVC_BASE}/issues/{iid}"
    out += scope_line
    out += carried
    out += next_line
    out += stop_line
    out += merge_warn
    out += recv_warn
    out += moved_line
    if bgs:
        out += "\nbg: " + " ".join(bgs)
    if drv_line:
        out += "\n" + drv_line
    return 200, out


def handle_followup(iid, form):
    """후속 이슈 등록(상세 계보 카드의 폼, 이슈 #30 2항). 새 이슈는
    parent_id=현재 이슈, 태그·프로젝트 연결 승계. close_parent(기본 켬)면 원
    이슈를 완료로 전환한다 — "종료는 완료 아니면 인계"에서 후속 등록이 곧
    인계가 되는 자리다. 성공은 302 → 새 이슈 상세(본문·발사를 이어서 채우는
    자리가 거기다)."""
    title = _f(form, "title").strip()
    # 크기(이슈 #703 크기 게이트) — 폼에 select 를 뒀지만 값이 비면 M.
    size = _f(form, "size") or "M"
    unblocked = []
    if not title:
        return 200, ui.page(
            "이슈",
            ui.alert("후속 제목이 비어 있다", "아무것도 만들지 않았다.",
                     "잔여 작업 한 줄을 적어라.") + _back_card(iid),
            active="/issues"), ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            if _f(form, "close_parent") == "1" and row["state"] != "done":
                # 후속을 만들기 전에 거절한다 — 만든 뒤 원 이슈만 안 닫으면 「후속은 됐고 닫기는 안 됐다」가 된다.
                refused = _session_close_refusal(iid, "후속 등록 폼의 원 이슈 완료(/issues/<N>/followup close_parent=1)")
                if refused is not None:
                    return refused
                import plainchat    # 함수 안 — plainchat 이 이 모듈을 부른다
                import teamsync
                if teamsync.judge_issue(conn, iid) and any(
                        plainchat.from_talk(conn, e) for e in tracker.register_asks(tracker.unanswered_decisions(conn, iid))):
                    # 후속도 팀 이슈로 선다 — 아래에서 옮길 등록 물음이 대화 때의 것이면 넘길 수 없다(이슈 #20544)
                    return 200, ui.page(
                        "이슈",
                        ui.alert("대화 때 올린 등록 물음이 답을 기다린다",
                                 "후속은 팀 이슈라 그 물음을 넘기지 않는다. 아무것도 만들지 않았다.",
                                 "그 결정에 먼저 답하거나, 원 이슈를 완료로 바꾸지 않고 후속만 등록해라.") + _back_card(iid),
                        active="/issues"), ""
            new_id = tracker.create(
                conn, title,
                # wait:decision 표식은 자식에 넘기지 않는다(결정 580.5) —
                # wait:push·wait:merge 복사는 이 판 이전 성질이라 그대로 둔다
                # (접면 리뷰 M1). 판 밖 발사 표식 둘(이슈 #768)도 안 넘긴다 —
                # 넘기면 사람이 만든 이 후속을 다음 tick 의 resume_on_slot 이
                # 사람 판정 없이 띄운다. 조정 표식(이슈 #841)도 안 넘긴다 —
                # 후속이 조정 이슈가 되면 발사가 조정자에게 간다.
                tags=",".join(t for t in (row["tags"] or "").split(",")
                             if t and t not in (tracker.WAIT_DECISION_TAG,
                                                tracker.WAIT_SLOT_TAG,
                                                # 계정 여유 대기 표식(이슈 #20259) — 자식이 부모의 계정 대기를
                                                # 물려받으면 여유 재개가 둘을 띄운다
                                                *tracker.LINE_TAGS, tracker.WAIT_PC_TAG,
                                                *SPAWN_TAGS, tracker.COORD_TAG,
                                                # 조수 표식(이슈 #20111) — 넘기면 후속이 둘째 조수로 뜬다
                                                secretary_ledger.TAG,
                                                # 임시 조수 표식(판 3) — 넘기면 후속이 임시 조수 셈에 들고 닫으면 결과 줄을 쓴다
                                                secretary_ledger.TEMP_TAG,
                                                # 띄우지 말라는 표식(이슈 #1481)은 그 판의 것이다
                                                tracker.NO_LAUNCH_TAG,
                                                # 판 밖 후속 표식(이슈 #1799)도 그 판의 것이다 — 후속은 그 판 트랙에 남는다
                                                tracker.OUTSIDE_TAG,
                                                # 위임 처분 보류 표식(이슈 #1963)은 그 이슈의 것이다 — 후속이 알림 없이 보류를 물려받지 않는다
                                                tracker.DISPOSE_HOLD_TAG, tracker.DISPOSE_LAUNCH_TAG)),
                parent_id=iid, size=size,
                # 부모의 프로젝트 연결은 만들 때 넘긴다 — 팀 판정이 만들 때 한 번에 선다(이슈 #2294 판 C 3.6)
                projects=_parent_pids(conn, iid),
                # 출처(이슈 #619 A2) — 계보 자리는 `web` 이 아니라 `child` 다.
                # 세션 칸은 넘기지 않아 스레드에 심긴 값을 물려받는다.
                src=("child", f"#{iid} 후속"))
            if new_id is None:
                return 200, ui.page(
                    "이슈",
                    ui.alert("후속을 만들지 못했다", "값이 허용 목록 밖이다.",
                             "제목을 바꿔 다시 시도해라.") + _back_card(iid),
                    active="/issues"), ""
            # create 는 이미 commit 됐다 — 이후 실패를 outer(_db_fail 의
            # "아무것도 바뀌지 않았다")로 접으면 거짓말이 되고, 그 말을 믿은
            # 재시도가 중복 후속을 만든다(독립 리뷰 I1, handle_session_launch
            # 의 add_session 분리와 같은 계약).
            try:
                tracker.add_log(conn, iid, f"{HANDOFF_MOVED_PREFIX}{new_id} 로 넘김")
                if _f(form, "close_parent") == "1" and row["state"] != "done":
                    # prev-state 가드는 위 if 조건에 이미 들어 있다(row 는 이
                    # 블록 진입 전에 조회한 스냅샷 — "done 이 아니었다"가
                    # 곧 F1 요구의 prev_state != "done" 이다).
                    # 답 없는 판 밖 등록 물음은 새 후속으로 옮긴다(이슈 #1473 리뷰 I1) — 부모와 함께
                    # 닫히면 그 발견은 다시 볼 자리가 없다. 다른 결정은 종전대로 둔다(이 판 밖).
                    _reg = tracker.register_asks(tracker.unanswered_decisions(conn, iid))
                    if _reg:
                        _carry_decisions(conn, iid, new_id, _reg)
                    if tracker.update(conn, iid, state="done", end_kind="인계"):     # 후속 등록이 곧 인계다
                        # 선행 해제 재료(이슈 #192 최종 리뷰 F1) — 실패는
                        # [] 로 접는다: 후속 등록·완료 전환은 이미 성공했으니
                        # 부가 기능인 알림 수집이 그 성공을 물리면 안 된다.
                        _move_deps(conn, iid)     # 기다리던 이슈는 새 후속을 기다린다(이슈 #20539)
                        try:
                            unblocked = tracker.done_facts(conn, iid).unblocked
                        except sqlite3.Error:
                            unblocked = []
            except sqlite3.Error as e:
                return 200, ui.page(
                    "이슈",
                    ui.alert(f"후속 #{new_id} 은 등록됐다 — 마무리만 실패했다",
                             str(e) or e.__class__.__name__,
                             "승계·완료 전환이 안 됐을 수 있다. 재등록하지 말고 "
                             "후속 이슈를 열어 확인해라.")
                    + ui.draft_taken(f"followup:{iid}") + _back_card(new_id), active="/issues"), ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if unblocked:
        _emit_unblocked(unblocked, iid)
    return 200, "", f"/issues/{new_id}"


# 재해석 재발사 가드 창(이슈 #55) — once 세션은 issue_session 에 안 남아
# "이미 돌고 있나"를 물을 데가 없다. 결정 로그의 [재해석] 발사 흔적이 유일한
# 근거라, 이 창 안의 재클릭은 거절한다(밖이면 실패한 발사의 재시도로 본다).
REINTERPRET_GUARD_SEC = 600


REDO_WHY = "재해석 재등록"       # 재해석 세션이 원 이슈를 닫을 때의 리포트 생략 사유 — `handle_close_api` 가 이 글로 그 닫기를 알아본다
# 재해석·판 짜기 세션이 채우는 자리 — 허용 규칙에서만 `*` 가 된다
ONCE_HOLES = ("<새 제목>", "<NEW>", "<배경 / 할 일 / 합격선>")
# 재해석 세션은 이슈에 안 묶여 닫기가 「정리 예약은 걸지 않는다」를 찍는다 — 정상인데 마지막 말에 경고처럼 옮겨 적었다(이슈 #20842)
REDO_CLOSE_NOTE = """   It prints that this session is not recorded on the issue and that no
   cleanup is scheduled. That is normal for a one-shot session: leave it out
   of your final message."""
# 두 세션은 `claude -p` 라 물을 사람이 없다. 새로 깐 관제소에서는 여기 적힌 것만 열린다(이슈 #20771)
ONCE_ONLY = """Nobody can approve a permission prompt in this session. Run each command
below as its own Bash call, exactly as written except for the <…> parts: no
`cd`, no chaining, no redirection, no variables, no other shell commands. A
different spelling is denied."""


def _once_file(iid, tag):
    """두 세션이 본문을 적을 임시 파일. 세션마다 새 폴더라 그 폴더에 가둔다(`_once_shut`). 폴더는 띄우는 기계의 wrapper 가 만든다."""
    return f"/tmp/watchdog-i{int(iid)}{tag}-{uuid.uuid4().hex[:12]}/body.md"


def _once_shut(row, tmp, model, files=()):
    """두 세션을 가둘 폴더(이슈 #20882) — 그 임시 폴더에서 떠서 저장소도 안 읽힌다. 첨부가 있으면 다른 PC 에 놓인 첨부 폴더도 읽기로 연다."""
    return dispatch.shut_for(model, os.path.dirname(tmp), *([f"{{wd_home}}/files/{int(row['id'])}"] if files else ()))


def _redo_cmds(row, tmp):
    """재해석 세션이 부를 명령 `(대체, 닫기, 알림)` — 발사문과 허용 규칙이 함께 읽는다.

    닫기에 `--keep-session` 을 달지 않는다 — once 세션은 `issue_session` 에 없어 닫기가 어차피 멈추지 않고, 달면 409 경고만 난다(이슈
    #20842). 조각은 받은 이슈로 조정 이슈를 적는다(`--to`) — 빠지면 목록이 「받은 이슈 모름」으로 세운다."""
    bin_, iid, cid = "{wd_bin}", row["id"], _fragment_of(row)
    if cid:
        return (f'{bin_}/issue-log {cid} "[조각 #{iid} 발견] <새 제목> — <배경 / 할 일 / 합격선>"',
                f'{bin_}/issue-close {iid} "재해석 재등록 → 조정 #{cid} 발견" --no-report "{REDO_WHY}" --end 인계 --to {cid}',
                prompt_pieces.plain_notify(f"재해석 발견 등록: #{iid} → 조정 #{cid}", url=f"{OPS_SVC_BASE}/issues/{cid}"))
    return (f'{bin_}/issue-followup {iid} "<새 제목>" --body-file {tmp} --no-launch --replace "재해석 재등록 — 원 이슈를 닫고 새 번호로 갈아탄다"',
            f'{bin_}/issue-close {iid} "재해석 재등록 → #<NEW>" --no-report "{REDO_WHY}" --end 인계',
            prompt_pieces.plain_notify(f"재해석 등록: #{iid} → #<NEW>", url=f"{OPS_SVC_BASE}/issues/<NEW>"))


def _file_rules(tmp):
    return [f"Edit(/{tmp})", f"Read(/{tmp})"]


def reinterpret_allow(conn, row, tmp):
    """재해석 세션에 열어 줄 허용 규칙(이슈 #20771) — 발사문이 시키는 명령 셋, 그 임시 파일, 이 이슈의 첨부 받기뿐이다."""
    swap, close, told = _redo_cmds(row, tmp)
    return [*(() if _fragment_of(row) else _file_rules(tmp)), prompt_pieces.rule(swap, ONCE_HOLES), prompt_pieces.rule(close, ONCE_HOLES),
            *prompt_pieces.notify_rule(told, ONCE_HOLES), *issue_file_view.prompt_rules(row["id"], tracker.files_for(conn, row["id"]))]


def _plan_cmd(iid, tmp):
    return f"{{wd_bin}}/issue-milestone {iid} --file {tmp}"


def milestone_allow(row, tmp):
    """판 짜기 세션에 열어 줄 허용 규칙(이슈 #20771) — 임시 파일과 장부 붙이기 하나뿐이다."""
    return [*_file_rules(tmp), prompt_pieces.rule(_plan_cmd(row["id"], tmp))]


def reinterpret_prompt(row, tmp="/tmp/watchdog-redo.md"):
    """재해석 세션 프롬프트(이슈 #55). memos.PROMPT 처럼 지시문은 영어, 산출물
    (새 이슈 제목·본문)은 한국어를 시킨다. 이슈 전문·결정 로그를 프롬프트에
    싣는다 — 세션이 조회 없이 바로 재작성하게(발사 프롬프트의 결정 로그 주입과
    같은 논거).

    조각(부모가 조정 이슈, 이슈 #883)은 2~4단계가 다르다 — 조각의 `issue-followup`
    은 어느 갈래로도 409 라 대체 이슈를 못 만들고, 만들었더라도 닫힘·머지 사건이
    조정자에게 안 닿는다. 대체는 조정 이슈 로그의 발견 줄(`[조각 #N 발견]`)로 넘기고
    조정자가 새 조각으로 띄운다. 일반 이슈의 2단계는 `--replace` 로 새 번호를 딴다(이슈 #1799 — `--outside` 면
    대체 이슈가 판 밖 표식을 받아 원 이슈의 다음 판·결정 이월에서 빠진다).

    첨부가 있으면 결정 로그 앞에 첨부 절(`_files_block`, 내려받기 명령)이 선다 — 새 이슈 판에서 파일과 함께 「다듬어
    담기」한 이슈(이슈 #2344 판 3, r1 점검 문항 23)는 첨부가 곧 이슈의 말이다. 첨부 없는 이슈는 종전 글 그대로다.

    `tmp` 는 새 본문을 적을 파일이다. 명령은 `_redo_cmds` 가 짓는다 — 허용 규칙(`reinterpret_allow`)이 같은 줄을 연다."""
    iid = row["id"]
    swap, close, told = _redo_cmds(row, tmp)
    P = prompt_pieces.protect               # 사람 글(제목·태그·본문·로그) — 이슈 #1153
    import tooltoken   # 함수 안 — 바깥 도구가 넣은 이슈의 본문 머리(이슈 #20434 판 2)
    body = P(tooltoken.wrap_for_prompt(row, (row.get("body") or "").strip() or "(본문 없음)"))
    tags = P(row.get("tags") or "-")
    title = P(tooltoken.title_for_prompt(row))
    url = f"{OPS_SVC_BASE}/issues/{iid}"
    head = f'''You are reinterpreting a personal tracker issue (관제소 이슈 #{iid}) whose
current wording is unclear, expensive to build context from, or bundles
several action items. Produce a clearer replacement issue and retire the
original. Work only with the CLI commands below — no code changes, no other
issues, no mail.

{ONCE_ONLY}

Current issue #{iid} 「{title}」 (태그: {tags}):
{body}
{_files_block(iid)}{P(_logs_block(iid))}
Issue URL: {url}

Steps:
1. Rewrite the issue in Korean so a future session can start working without
   re-deriving context. New title: one specific line, 60 chars or less. New
   body sections: `배경` (why this work exists, 1-3 lines, mention 원 이슈
   #{iid}), `할 일` (`- [ ]` checklist of concrete action items), `합격선`
   (1-2 lines defining done). Keep every fact and requirement from the
   original — reinterpret and restructure, never invent scope and never drop
   items. If the original bundles several topics, keep them as separate
   checklist items in this ONE issue (do not create multiple issues).
'''
    cid = _fragment_of(row)
    if cid:
        return head + f'''2. This issue is a fragment of coordination issue #{cid}. A fragment cannot
   register a follow-up issue — the server refuses `issue-followup` with 409 —
   so the replacement goes to the coordinator as a finding line on the
   coordination issue, and the coordinator raises a new fragment from it.
   Compress the new title and the three sections from step 1 into ONE line
   (sections joined with " / ") and keep the `[조각 #{iid} 발견]` head exactly:
   {swap}
   Remove double quotes, backticks, backslashes and `$` from the text before
   substituting.
3. Close the original (--end 인계: this work moved to the coordinator as a finding):
   {close}
{REDO_CLOSE_NOTE}
4. Notify:
   {told}'''
    return head + f'''2. Write the new body to {tmp} with the
   Write tool (the file does not exist yet) and register the replacement,
   chained to the original. `--replace` is mandatory here: reinterpretation
   means retiring this issue for a new number, and without it an issue that
   carries a 합격선 section gets another round appended instead of a
   replacement — nothing new is created and step 3 would close the original
   anyway. Do not use `--outside` instead: that marks the new issue as work
   outside this issue's scope, so it would not be the next pan and step 3
   could not carry unanswered decisions into it:
   {swap}
   Remove double quotes, backticks, backslashes and `$` from the title before
   substituting. The first output line is `followup #<NEW> — <url>` — read <NEW> from it.
3. Close the original (--end 인계: this work moved to the new issue, issue #703):
   {close}
{REDO_CLOSE_NOTE}
4. Notify:
   {told}'''


def _once_opts(conn, which):
    """판 짜기(`plan`)·재해석(`redo`) 세션의 설정 모델·effort. `-` 는 지정 안 함이고, 못 읽으면 공장값으로 띄운다.
    `picked` 는 공장값이 아닌 곳(내 값·팀)에서 온 칸이다(`dispatch.swapped`)."""
    out, picked = {}, []
    for what in ("model", "effort"):
        key = f"once.{which}_{what}"
        try:
            got = defaults.resolve(conn, key)
            value = got.value
            if got.src != "factory":
                picked.append(what)
            elif what == "model":
                value = driver.unset_model(value, conn)
        except sqlite3.Error:
            value = defaults.spec(key).default
        out[what] = None if value == "-" else value
    return {**out, "picked": tuple(picked)}


def _once_unsure(conn, iid, head, what, e):
    """떴는지 모르는 한 번짜리의 답 — 연타 막이가 읽는 접두 `head` 로 로그를 남긴다. 떴으면 다시 누른 것이 둘째 세션이다."""
    try:
        tracker.add_log(conn, iid, f"{head} {what} 세션이 떴는지 모른다 — {_one_line(str(e))}")
    except sqlite3.Error:
        pass
    return f"{what} 세션이 떴는지 모른다({_one_line(str(e))}). 떴으면 곧 결과가 나온다. 아무 일도 없으면 10분 뒤에 다시 눌러라"


def _launch_reinterpret(conn, row):
    """재해석 세션 발사(공유 — 상세 버튼·빠른등록 다듬어 담기). 성공 None,
    거절·실패는 사유 문자열(tracker.set_parent 와 같은 계약).

    가드 둘: done 이슈(재해석은 '닫고 다시 등록'이라 닫힌 이슈엔 무의미),
    최근 REINTERPRET_GUARD_SEC 내 재발사(연타 = 재해석 이슈 중복)."""
    iid = row["id"]
    if row["state"] == "done":
        return "완료된 이슈다 — 재해석은 열린 이슈에서만 된다"
    try:
        threshold = time.strftime(
            "%Y-%m-%dT%H:%M:%S",
            time.localtime(time.time() - REINTERPRET_GUARD_SEC))
        for e in tracker.logs(conn, iid):
            if e["text"].startswith("[재해석]") and e["at"] >= threshold:
                return ("재해석 세션이 이미 발사됐다 — 완료되면 새 이슈가 "
                        "계보에 나타난다. 실패한 것 같으면 10분 뒤 다시 눌러라")
    except sqlite3.Error:
        pass  # 가드 조회 실패로 발사를 막지 않는다 — 중복은 사람이 지울 수 있다
    try:
        opts = _once_opts(conn, "redo")
        with driver.choosing(int(iid), opts["model"] or "-"):
            cwd, _eid = dispatch.launch_place(conn, row["id"], kind="oneshot")
        tmp = _once_file(iid, "re")
        res = dispatch.run_claude(
            reinterpret_prompt(row, tmp), f"i{iid}re{int(time.time())}",
            cwd=cwd, once=True, issue_id=iid, allow=reinterpret_allow(conn, row, tmp),
            shut=_once_shut(row, tmp, opts["model"], tracker.files_for(conn, iid)), **opts)
        _name, rc, out = res
    except errand.Unsure as e:
        return _once_unsure(conn, iid, "[재해석]", "재해석", e)
    except Exception as e:  # noqa: BLE001 — ssh 경계, 원인 불문 화면으로 낸다
        return f"발사하지 못했다: {e or e.__class__.__name__}"
    if rc != 0:
        return f"발사하지 못했다 rc={rc}: {(out or '').strip()[:200]}"
    try:
        tracker.add_log(conn, iid, "[재해석] 재해석 세션 발사 — 완료되면 새 "
                                   "이슈가 계보에 등록되고 이 이슈는 닫힌다")
    except sqlite3.Error:
        pass  # 발사는 이미 사실 — 로그 실패를 실패로 내면 재발사(중복)를 부른다
    _log_swap(conn, iid, dispatch.replaced(res)[1])
    return None


def handle_reinterpret(iid, form):
    """POST /issues/<id>/reinterpret — 계보 카드의 재해석 버튼(이슈 #55).
    성공은 302 → 이 이슈 상세(방금 남은 [재해석] 로그가 진행 중 표식이다)."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            err = _launch_reinterpret(conn, row)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if err:
        return 200, ui.page(
            f"이슈 #{iid}",
            ui.alert("재해석을 시작하지 못했다", err) + _back_card(iid),
            active="/issues"), ""
    return 302, "", f"/issues/{iid}"


def milestone_prompt(row, tmp="/tmp/watchdog-plan.md"):
    """판 짜기 once 세션 프롬프트(이슈 #107 5항 b층 → #115 승격). reinterpret
    처럼 지시문은 영어, 산출물은 한국어. 이슈 전문·로그·상류 지침을 그대로
    실어 세션이 조회 없이 판단하게 한다. 분량 판정(크기·판수)이 선행하고,
    한 판이면 기존 이정표 4절, 여러 판이면 판 블록(spec §4 계약)을 산출한다. `tmp` 는 장부를 적을 파일이고, 명령(`_plan_cmd`)은 허용
    규칙(`milestone_allow`)과 함께 읽는다."""
    iid = row["id"]
    url = f"{OPS_SVC_BASE}/issues/{iid}"
    P = prompt_pieces.protect               # 사람 글(제목·본문·로그·상류) — 이슈 #1153
    import tooltoken   # 함수 안 — 바깥 도구가 넣은 이슈의 본문 머리(이슈 #20434 판 2)
    body = tooltoken.wrap_for_prompt(row, row.get("body") or "(본문 없음)")
    return f'''You are a planning-only session for 관제소 issue #{iid}. First
judge how much work this issue is, then produce either a pre-launch milestone
plan (one session) or a split plan (several sessions), attach it, then stop.

{ONCE_ONLY}

Issue #{iid} 「{P(tooltoken.title_for_prompt(row))}」
{P(body)}
{P(_logs_block(iid) + _upstream_block(iid))}
Issue URL: {url}

Steps:
1. Judge the workload on two axes: `크기` (human effort — S=반나절, M=하루,
   L=이틀+) and `판수` (how many Claude sessions this needs). Apply these
   session-boundary principles, in order:
   - External dependencies cut first: end a 판 right BEFORE any point that
     needs a human decision, a batch push, someone's reply, or a physical
     resource (boot, delivery, permission). Give such a 판 a `대기:` line —
     a session launched before its dependency resolves has nothing to do.
   - Between those cuts, slice vertically: each 판 must be mergeable on its
     own. Make the `범위:` line show which axis you cut along (path /
     interface / data range / rule simplification).
   - Horizontal exceptions, exactly two: the FIRST 판 may be a research or
     design 판 when investigation is heavy, and the LAST 판 may be a
     verification/merge-gate 판 when eyes-on checks or human gates are
     needed. Never stack several implementation 판 in front of one big
     verification 판.
   - Order: dependency-free work first, research 판 first (remove
     uncertainty early), externally-blocked 판 after their dependency.
2. Write the plan in Korean, markdown, 60 lines or less. It MUST begin with
   exactly these three lines (fixed form — the server parses them):
   크기: S|M|L
   판수: N
   근거: <one line — name the external-dependency points, merge units, or
   research weight that decided the numbers>
   If 판수 is 4 or more, add directly below the head:
   > ⚠ 프로젝트 승격 검토: <one line>
   Then:
   - If 판수 is 1: the four sections as before — `착수 계획` (ordered steps
     with scope), `이정표` (2-5 checkpoints, each with a one-line 완료
     판정), `예상 차단점` (concrete hosts, paths, approvals), `필요 자원`.
   - If 판수 is 2 or more: one block per 판, fixed form:
     ### 판 k/N — <판 제목>
     범위: <what this 판 closes, with a "~는 밖" negative boundary>
     크기: <S|M|L for this 판 alone — may omit the line>
     완료 판정: <one line>
     대기: <omit the line if none; push | merge | 결정: <요지> | 자원: <요지>>
       (merge = needs only the previous 판's branch landed on local develop;
        push = verifiable only after the batch push, e.g. CI results)
     Do NOT give 판 1 a title — the original issue keeps its title. Write
     each block as a handoff document: its session must be able to start
     from the block alone — name predecessor outputs, verification
     commands, and pass criteria.
   Ground every claim in the issue text above — do not invent scope.
3. Save it to {tmp} with the Write tool
   (the file does not exist yet) and attach:
   {_plan_cmd(iid, tmp)}
4. Do not modify any code, do not close the issue, do not register followups.
   This session only plans.'''


def _launch_milestone(conn, row):
    """이정표 once 세션 발사. 성공 None, 거절·실패는 사유 문자열
    (_launch_reinterpret 와 같은 계약·같은 가드 구조)."""
    iid = row["id"]
    if row["state"] == "done":
        return "완료된 이슈다 — 판 짜기는 열린 이슈에서만 한다"
    try:
        threshold = time.strftime(
            "%Y-%m-%dT%H:%M:%S",
            time.localtime(time.time() - MILESTONE_GUARD_SEC))
        for e in tracker.logs(conn, iid):
            if e["text"].startswith("[이정표 발사]") and e["at"] >= threshold:
                return ("판 짜기 세션이 이미 발사됐다 — 완료되면 본문에 구획이 "
                        "붙고 폰 알림이 온다. 실패한 것 같으면 10분 뒤 다시 "
                        "눌러라")
    except sqlite3.Error:
        pass  # 가드 조회 실패로 발사를 막지 않는다(reinterpret 와 같은 판단)
    try:
        opts = _once_opts(conn, "plan")
        with driver.choosing(int(iid), opts["model"] or "-"):
            cwd, _eid = dispatch.launch_place(conn, row["id"], kind="oneshot")
        tmp = _once_file(iid, "ms")
        res = dispatch.run_claude(
            milestone_prompt(row, tmp), f"i{iid}ms{int(time.time())}",
            cwd=cwd, once=True, issue_id=iid, allow=milestone_allow(row, tmp),
            shut=_once_shut(row, tmp, opts["model"]), **opts)
        _name, rc, out = res
    except errand.Unsure as e:
        return _once_unsure(conn, iid, "[이정표 발사]", "판 짜기", e)
    except Exception as e:  # noqa: BLE001 — ssh 경계, 원인 불문 화면으로 낸다
        return f"발사하지 못했다: {e or e.__class__.__name__}"
    if rc != 0:
        return f"발사하지 못했다 rc={rc}: {(out or '').strip()[:200]}"
    try:
        # `[이정표 발사]` 접두는 연타 가드 판별 문자열 — 라벨 승격과 무관하게
        # 유지한다(바꾸면 가드가 옛 로그를 못 본다).
        tracker.add_log(conn, iid, "[이정표 발사] 판 짜기 세션 발사 — "
                                   "완료되면 본문에 구획이 붙고 폰 "
                                   "알림이 온다")
    except sqlite3.Error:
        pass  # 발사는 이미 사실 — 로그 실패를 실패로 내면 재발사(중복)를 부른다
    _log_swap(conn, iid, dispatch.replaced(res)[1])
    return None


def handle_milestone_launch(iid, form):
    """POST /issues/<id>/milestone-launch — 프리플라이트 화면·발사 카드의
    이정표 산출 버튼(이슈 #107 5항). 성공은 302 → 상세([이정표 발사] 로그가
    진행 중 표식이다)."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            err = _launch_milestone(conn, row)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if err:
        return 200, ui.page(
            f"이슈 #{iid}",
            ui.alert("판 짜기를 시작하지 못했다", err) + _back_card(iid),
            active="/issues"), ""
    return 302, "", f"/issues/{iid}"


def handle_scope_api(iid, text, *, not_same=""):
    """POST /issues/<id>/scope — 착수 세션이 승인받은 이번 판 합격선을 이슈
    본문에 박는다(이슈 #487, CLI `bin/issue-scope`). milestone 과 같은 계약
    (헤더 토큰 + raw 본문).

    이 구획의 유무가 `handle_handoff_api` 의 갈림길이다 — 있으면 합격선 안
    잔여를 새 번호 없이 이어붙이고, 없으면 종전대로 후속 이슈를 만든다.
    받은 글의 표지 줄은 `marked_text` 가 고른다(이슈 #2173 — 맨 앞·끝 한 쌍은 벗기고 남으면 400).
    `- 밖:` 칸(`issue-scope --out`)이 열린 이슈가 이미 하는 일이면 422 다(이슈 #20836, `not_same` 은 지나는 번호 `2684,2690`)."""
    text, refused = marked_text(text, SCOPE_BEGIN, SCOPE_END)
    if not text:
        return 400, "합격선이 비었다 — 아무것도 바꾸지 않았다"
    if refused:
        return 400, refused
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            done = scopeout.scope_refusal(conn, iid, text, not_same=_not_same(not_same))
            if done:
                return 422, done
            new_body = apply_scope(row["body"], text)
            if not tracker.update(conn, iid, body=new_body):
                return 500, f"본문을 바꾸지 못했다: #{iid}"
            tracker.add_log(conn, iid, SCOPE_LOG)
            hand = handwritten_scope(new_body)
            # 점검 없이 합격선을 기록한 요건 이슈(이슈 #1975 설계 6.9) — 경고만, 거절하지 않는다. 저장은 이미
            # 끝났으니 이 조회가 실패하면 경고만 빠진다(「저장하지 못했다」로 접으면 거짓말이다).
            rid = requirement.req_of(row)
            try:
                unchecked = rid is not None and requirement.check_rounds(conn, iid) == 0
            except sqlite3.Error:
                unchecked = False
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    out = [f"scope #{iid} — {OPS_SVC_BASE}/issues/{iid}"]
    if "- 밖:" not in text:
        # 거부하지 않는 이유: 합격선 한 줄만으로도 갈림길은 돈다. 여기서
        # 막으면 얻는 것 없이 기록만 못 하게 된다(spec §3.1).
        out.append("warn: `- 밖:` 줄이 없다 — 부정형 경계가 없으면 종료 판정이 "
                   "흐려진다(등록은 됐다)")
    if unchecked:
        out.append(REQ_CHECK_SCOPE_WARN.format(req=rid))
    if hand:
        out.append(HAND_SCOPE_WARN)
    return 200, "\n".join(out)


# 원장 거절 사유 목록의 상한(오류 줄 수) — 넘치면 마지막 줄이 「… 외 N건」이다.
LEDGER_ERR_LINES = 20


def _ledger_errors(errs):
    """`ledger.validate` 오류 → 400 평문. 첫 줄 한 줄 뒤에 오류마다 한 줄(`  3행: 사유` ·
    표 전체에 걸린 것은 행 번호 없이), 오류 줄은 LEDGER_ERR_LINES 줄까지다. 넘칠 때
    말없이 자르면 「이것만 고치면 된다」로 읽히므로 마지막 줄이 나머지 건수를 말한다."""
    shown = errs if len(errs) <= LEDGER_ERR_LINES else errs[:LEDGER_ERR_LINES - 1]
    lines = ["원장 형식이 어긋났다 — 아무것도 바꾸지 않았다"]
    lines += [f"  {n}행: {why}" if n else f"  {why}" for n, why in shown]
    if len(shown) < len(errs):
        lines.append(f"  … 외 {len(errs) - len(shown)}건")
    return "\n".join(lines)


def handle_ledger_api(iid, text):
    """POST /issues/<id>/ledger — 조정자가 계획 원장을 조정 이슈 본문에 쓴다(이슈 #841
    spec 11.2, CLI `bin/issue-ledger`). scope 와 같은 계약(헤더 토큰 + raw 본문, 평문 응답).

    쓰는 쪽은 조정자 하나다 — 관제소는 원장을 고치지 않는다(두 쪽이 같은 표를 고치면 서로
    덮어써 갱신을 잃는다). 그래서 표를 **통째로** 받아 구획을 갈아 끼울 뿐, 한 행만 고치는
    길은 없다. 본문은 표만 보낸다 — 마커는 이 함수가 두른다. 받은 글은 **떼지 않고 그대로**
    검사한다(`ledger.validate`) — 오류의 줄 번호가 보낸 파일의 줄 번호이도록(앞 빈 줄과 머리 줄도
    센다). 맨 앞 머리(`## 계획 원장`) 한 줄은 있어도 되고(구획에는 `ledger.table_text` 가 머리를 뗀
    표만 싣는다), 그 밖의 표 밖 줄은 거절한다. 거절은 전부 아무것도 안 쓴다: 400(비었다·마커를
    실었다·형식이 어긋났다·조정 이슈가 아니다) · 404(없는 이슈) · 409(본문의 마커 짝이 깨졌다).

    409 인 까닭: 한쪽 마커만 지워진 본문에 `_apply_marked` 를 부르면 두 번째 구획이 붙어
    원장이 둘이 된다 — 사람이 본문을 고친 뒤에 다시 써야 한다."""
    raw = text or ""
    if not raw.strip():
        return 400, "원장이 비었다 — 아무것도 바꾸지 않았다"
    if LEDGER_BEGIN in raw or LEDGER_END in raw:
        return 400, "마커는 싣지 마라 — 표만 보낸다"
    rows, errs = ledger.validate(raw)
    if errs:
        return 400, _ledger_errors(errs)
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            # 쉼표로 쪼갠 태그 전체를 비교한다 — 「조정자」 같은 남의 태그를 잡지 않는다.
            if tracker.COORD_TAG not in (row["tags"] or "").split(","):
                return 400, f"#{iid} 는 조정 이슈(태그 「{tracker.COORD_TAG}」)가 아니다"
            if not ledger.markers_ok(row["body"]):
                return 409, "본문의 원장 마커 짝이 깨졌다 — 본문을 고친 뒤 다시 써라"
            new_body = _apply_marked(row["body"], LEDGER_BEGIN, LEDGER_END,
                                     LEDGER_HEAD, ledger.table_text(raw))
            if not tracker.update(conn, iid, body=new_body):
                return 500, f"본문을 바꾸지 못했다: #{iid}"
            counts = ledger.counts_line(rows)
            tracker.add_log(conn, iid, f"[계획 원장] 갱신 — {counts}")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    return 200, f"ledger #{iid} — {counts}"


def log_secretary_day(conn, iid, rows):
    """`[조수 하루]` 줄을 남기고 그 글을 준다. 같은 날을 또 접었는데 새로 끝난 일이 없으면 남기지 않고 `""` 다 — 넘기기가 거절돼
    원장을 다시 보냈거나 발사에 실패해 다시 돌린 때다. 새로 끝난 일이 있으면 그 수로 한 줄 더 남긴다."""
    line = secretary_ledger.day_line(rows)
    last = conn.execute("SELECT text FROM issue_log WHERE issue_id=? AND text LIKE ? ORDER BY id DESC LIMIT 1",
                        (iid, f"{secretary_ledger.DAY_HEAD} %")).fetchone()
    if last and last["text"].split(" 끝 ")[0] == line.split(" 끝 ")[0] and all(r.state != secretary_ledger.DONE for r in rows):
        return ""
    tracker.add_log(conn, iid, line)
    return line


def handle_secretary_ledger_api(iid, text, day=False):
    """POST /issues/<id>/secretary-ledger — 조수가 조수 원장을 자기 이슈 본문에 쓴다(이슈 #20111, CLI
    `bin/secretary-ledger`). 계약은 `handle_ledger_api` 와 같다 — 표를 통째로 받아 구획만 갈아 끼우고, 받은 글을
    떼지 않고 검사해 오류의 줄 번호가 보낸 파일의 것이다.

    `day`(CLI `--day`, 새벽 교체)면 하루를 접는다 — 받은 표의 「끝」 행을 세어 `[조수 하루]` 줄을 남기고 본문에는 그 행을 뺀
    표를 쓴다. 세는 일을 세션에 맡기지 않는다.

    같은 표를 다시 보내도 로그를 남긴다 — 그 줄의 시각이 원장이 최신인지 재는 근거다. 거절은 전부 아무것도 안 쓴다:
    400(비었다·마커를 실었다·형식·조수 이슈가 아니다) · 404(없는 이슈) · 409(닫힌 이슈·마커 짝이 깨졌다)."""
    raw = text or ""
    if not raw.strip():
        return 400, "원장이 비었다 — 아무것도 바꾸지 않았다"
    if secretary_ledger.BEGIN in raw or secretary_ledger.END in raw:
        return 400, "마커는 싣지 마라 — 표만 보낸다"
    rows, errs = secretary_ledger.validate(raw)
    if errs:
        return 400, _ledger_errors(errs)
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            if not secretary_ledger.is_secretary(row):
                return 400, f"#{iid} 는 조수 이슈(태그 「{secretary_ledger.TAG}」)가 아니다"
            if row["state"] == "done":
                return 409, f"닫힌 이슈다: #{iid} — 아무것도 바꾸지 않았다"
            if not secretary_ledger.markers_ok(row["body"]):
                return 409, "본문의 원장 마커 짝이 깨졌다 — 본문을 고친 뒤 다시 써라"
            new_body = _apply_marked(row["body"], secretary_ledger.BEGIN, secretary_ledger.END,
                                     secretary_ledger.HEAD,
                                     (secretary_ledger.without_done if day else secretary_ledger.table_text)(raw))
            if not tracker.update(conn, iid, body=new_body):
                return 500, f"본문을 바꾸지 못했다: #{iid}"
            count = f"열린 일 {secretary_ledger.open_count(rows)}개"
            tracker.add_log(conn, iid, f"{secretary_ledger.LOG_HEAD} 갱신 — {count}")
            if day:
                line = log_secretary_day(conn, iid, rows)
                count += f" · {line}" if line else " · 오늘은 이미 접었다"
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    return 200, f"secretary-ledger #{iid} — {count}"


def handle_milestone_api(iid, text):
    """POST /issues/<id>/milestone — 이정표 once 세션이 부르는 CLI 평문 경로
    (`bin/issue-milestone`, handoff 와 같은 계약: 헤더 토큰 + raw 본문).
    본문(markdown)을 이슈 body 의 마커 구획으로 넣고 폰에 '발사 가능'을
    알린다. 판 장부를 다시 등록하면 새 글에 상태 줄이 없는 판은 옛 장부의
    같은 판 상태 줄을 그대로 옮긴다(이슈 #1779 — 끝남·진행을 잃지 않는다). 받은 글의 표지 줄은
    `marked_text` 가 고른다(이슈 #2173 — 맨 앞·끝 한 쌍은 벗기고 남으면 400)."""
    text, refused = marked_text(text, MILESTONE_BEGIN, MILESTONE_END)
    if not text:
        return 400, "이정표 본문이 비었다 — 아무것도 바꾸지 않았다"
    if refused:
        return 400, refused
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            title = row["title"]
            text, kept = pan_ledger.carry_status(row["body"], text)
            new_body = apply_milestone(row["body"], text)
            if not tracker.update(conn, iid, body=new_body):
                return 500, f"본문을 바꾸지 못했다: #{iid}"
            # 머리 3줄 → size/sessions 기록(이슈 #115 §4). 파싱 실패는 그
            # 축만 건너뛴다 — 구획 저장이 본래 기능이고 파싱은 부가다(fail-open).
            size, sessions = parse_plan_head(text)
            fields = {}
            if size:
                fields["size"] = size
            if sessions:
                fields["sessions"] = sessions
            if fields:
                tracker.update(conn, iid, **fields)
            tracker.add_log(conn, iid, "[이정표] 판 짜기 갱신"
                            + (f" — 상태 줄 {kept}개 보존" if kept else ""))
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    try:
        # 알림은 부가 기능 — 실패가 저장 응답을 막으면 안 된다(결정 알림과
        # 같은 계약). 사람이 이 알림을 받고 발사 버튼을 누르는 흐름이다.
        # 판이 여럿이어도 쪼개지 않는다 — 같은 이슈에서 판마다 머지로 잇는다(이슈 #1779).
        head = f"🗺 판 짜기 완료: #{iid} {title}"
        if sessions and sessions >= 2:
            body = (f"판 {sessions}개 장부가 붙었다 — 같은 이슈에서 판마다 머지로 잇는다. "
                    "이슈를 열어 계획을 확인하고 발사해라")
        else:
            body = "발사 가능하다 — 이슈를 열어 계획을 확인하고 발사해라"
        notify.emit("plan_ready", head, body=body,
                    url=f"{OPS_SVC_BASE}/issues/{iid}", issue_id=iid,
                    tags=["world_map"],
                    about="", gist=(f"판 {sessions}개 계획이 섰다 — 확인하고 발사해라" if sessions and sessions >= 2
                                    else "판 짜기가 끝났다 — 확인하고 발사해라"))
    except Exception:  # noqa: BLE001
        pass
    return 200, f"milestone #{iid} — {OPS_SVC_BASE}/issues/{iid}"


def _split_error(iid, why):
    """분할 실행 불가 오류 카드(확인 화면·POST 공용) — 본문 무변경 신호."""
    return 200, ui.page(
        f"이슈 #{iid}",
        ui.alert("분할을 실행할 수 없다", why) + _back_card(iid),
        active="/issues")


def split_refusal(iid, bin_):
    """새 분할 거절 글(이슈 #1779 D10) — 분할 화면·POST(`bin/issue-split` 이 그 화면 글을 찍는다)와 판 장부 이슈의
    `issue-followup --replace` 거절이 같은 말을 쓴다. `bin_` 는 `cli_bin_for(auth.current())`."""
    return (f"새 분할은 만들지 않는다(#1779) — 판은 같은 이슈의 판 장부로 잇는다. "
            f"장부 등록: {bin_}/issue-milestone {iid} --file <장부.md> · "
            f"판 상태: {bin_}/issue-pan {iid} <판> <상태>")


def _split_refused(iid):
    """GET·POST /issues/<id>/split 공용 — 있는 이슈면 늘 거절 화면, 없으면 404. (code, html)."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page("이슈", ui.alert(
            "지금은 조회가 안 된다", str(e) or e.__class__.__name__),
            active="/issues")
    if row is None:
        return 404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues")
    return _split_error(iid, split_refusal(iid, cli_bin_for(auth.current())))


def render_split_confirm(token, iid):
    """GET /issues/<id>/split — 옛 분할 실행 확인 화면(이슈 #115 §5). 새 분할은 만들지 않으므로(이슈 #1779 D10)
    POST 와 같은 거절 글과 판 장부 길만 보인다 — 실행 단추는 없다. `token` 은 라우트 계약으로 받기만 한다. (code, html)."""
    return _split_refused(iid)


def handle_split(iid, form):
    """POST /issues/<id>/split — 새 분할을 거절한다(이슈 #1779 D10). 판을 새 이슈로 쪼개는 길이 판이 조용히
    사라지는 길이었다. 규칙 글만 바꾸면 옛 문서를 읽은 세션이 습관대로 부르므로 코드로 막는다 — confirm·구획·
    상태를 가리지 않고 있는 이슈면 늘 거절 화면(「분할을 실행할 수 없다」, `split_refusal`)이고 아무것도 쓰지
    않는다. 이미 도는 사슬은 옛 장치(`_next_open_pan`·닫기 뒤 이어발사)로 끝까지 간다. (code, html, location)."""
    return _split_refused(iid) + ("",)


def handle_parent(iid, form):
    """POST /issues/<id>/parent — 계보 카드의 부모 지정 폼(이슈 #55). 빈 값은
    해제. 순환·자기 참조·없는 이슈는 tracker.set_parent 가 거절한다. 값이
    그대로면 로그 없이 302 — 저장 연타가 로그를 도배하면 안 된다."""
    raw = _f(form, "parent_id").strip()
    try:
        pid = int(raw) if raw else None
    except ValueError:
        return 200, ui.page(
            f"이슈 #{iid}",
            ui.alert("부모를 지정하지 못했다", f"이슈 번호가 아니다: {raw[:40]}")
            + _back_card(iid), active="/issues"), ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            if row["parent_id"] == pid:
                return 302, "", f"/issues/{iid}"
            err = tracker.set_parent(conn, iid, pid)
            if err is None:
                try:
                    tracker.add_log(conn, iid,
                                    f"[계보] 부모를 #{pid} 로 지정" if pid
                                    else "[계보] 부모 해제")
                except sqlite3.Error:
                    # set_parent 는 이미 commit 됐다 — 로그 실패를 outer 로
                    # 접으면 "아무것도 바뀌지 않았다"가 거짓말이 된다
                    # (handle_followup 의 create-후 계약과 같은 논거, 독립
                    # 리뷰 I1). 재시도는 위 no-op 경로로 수렴해 무해하다.
                    pass
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if err:
        return 200, ui.page(
            f"이슈 #{iid}",
            ui.alert("부모를 지정하지 못했다", err) + _back_card(iid),
            active="/issues"), ""
    return 302, "", f"/issues/{iid}"


def handle_dep(iid, form):
    """선행 추가·제거·제안 확정(이슈 #192·#20619). form: op=add|del|confirm, dep_id. 거절 사유는
    tracker 가 주는 문자열을 그대로 싣는다 — handle_parent 계약."""
    back = safe_back(_f(form, "back"))
    try:
        dep_id = int(_f(form, "dep_id"))
    except ValueError:
        return 400, ui.page(
            "선행 지정",
            ui.alert("선행을 지정하지 못했다", "dep_id 가 숫자가 아니다") +
            _back_card(iid), active="/issues"), ""
    try:
        conn = tracker.connect()
        try:
            if _f(form, "op") == "del":
                err = tracker.remove_dep(conn, iid, dep_id)
            elif _f(form, "op") == "confirm":
                err = None if tracker.confirm_dep(conn, iid, dep_id) else "그새 지워졌거나 이미 확정된 제안이다 — 이슈를 다시 읽어 확인해라"
            else:
                err = tracker.add_dep(conn, iid, dep_id)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if err:
        return 400, ui.page(
            "선행 지정",
            ui.alert("선행을 지정하지 못했다", err) + _back_card(iid),
            active="/issues"), ""
    return 200, "", detail_loc(iid, back)


def handle_req(iid, form):
    """POST /issues/<id>/req — 요건 지정·내리기·달기·해제·고치기(이슈 #1556). form: op=promote|demote|attach|detach|set,
    req(attach 의 요건 번호, `#` 접두 허용), requester·recipient, fmt=json(있으면 JSON 으로 답한다).

    폼 그대로 오면(JS 없음, CLI) 성공은 302 → 이 이슈 상세 `?rq=<코드>#req`(코드는 `req_card.toast_text` 가 알림 한 줄로
    바꾼다), 거절은 400 과 사유 한 줄 — 사유는 `requirement` 가 ValueError 로 주는 문장 그대로다. `fmt=json` 이면 성공은
    `{"ok":true,"prev":{"req","requester","recipient"},"msg","undo",…}`(`undo` 는 되돌리기가 보낼 폼 칸 — 해제·변경 →
    옛 요건에 달기, 지정 → 내리기, 내리기 → 뗀 번호만 다시 지정(`only=2,4`, 뗀 것이 없으면 `-`), 고치기 → 옛 값.
    되돌릴 것이 없으면(이미 그 요건에 달린 이슈에 달기 등) null), 거절은 `{"ok":false,"error"}`.
    지정은 `attached`·`skipped`, 내리기는 `detached`, 달기는 `req` 를 함께 싣는다(시안 판단 36·37). `only` 가 없는
    지정은 후보를 훑는다(옛 CLI·화면 단추).

    `set` 은 **온 칸만** 바꾼다. 폼 파서는 빈 값을 버리므로(`parse_qs`) 비우려면 `-` 를 보내거나, 화면 폼처럼 칸 이름을
    `set` 으로 함께 실어 「실었다」를 밝힌다(`handle_set` 과 같은 관례 — 그 칸이 빠졌으면 비움이다). `promote` 는 빈 값을
    안 준 것으로 본다 — 올리는 순간 이미 적힌 요청자를 폼의 빈 칸이 지우면 안 된다."""
    back = safe_back(_f(form, "back"))
    op = _f(form, "op")
    as_json = _f(form, "fmt") == "json"
    named = set(form.get("set") or [])

    def _name(key, clearing):
        v = _f(form, key).strip()
        if not v:
            return "" if clearing and key in named else None
        return "" if clearing and v == "-" else v

    def _refused(code, why):
        if as_json:
            return code, json.dumps({"ok": False, "error": why}, ensure_ascii=False), ""
        if code == 404:
            return 404, ui.page("이슈", ui.empty(why), active="/issues"), ""
        return code, ui.page("요건", ui.alert("요건을 바꾸지 못했다", why) + _back_card(iid), active="/issues"), ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return _refused(404, "없는 이슈다")
            old = row["req_id"]
            prev = {"req": old, "requester": row["requester"] or "", "recipient": row["recipient"] or ""}
            extra, undo = {}, None
            try:
                if op == "promote":
                    only = _f(form, "only").strip()
                    extra = requirement.promote(conn, iid, requester=_name("requester", False),
                                                recipient=_name("recipient", False),
                                                only=requirement.parse_only(only) if only else None)
                    code, undo = f"promote.{extra['shown']}", {"op": "demote"}
                elif op == "demote":
                    extra = requirement.demote(conn, iid)
                    # 되돌리기는 뗀 번호 그대로 다시 단다(`only`) — 후보를 새로 훑으면 내리기의 역이 아니다
                    code = f"demote.{extra['shown']}"
                    undo = {"op": "promote", "only": ",".join(map(str, extra["detached"])) or "-"}
                elif op == "attach":
                    target = requirement.parse_req_num(_f(form, "req"))
                    changed = requirement.attach(conn, iid, target)
                    extra = {"req": target}
                    moved = old is not None and old != target
                    code = (f"move.{target}" if moved else f"attach.{target}" if changed else f"same.{target}")
                    undo = ({"op": "attach", "req": str(old)} if moved
                            else {"op": "detach"} if old is None else None)
                elif op == "detach":
                    requirement.detach(conn, iid)
                    code = f"detach.{old}" if old is not None else "detach"
                    undo = {"op": "attach", "req": str(old)} if old is not None else None
                elif op == "set":
                    requirement.set_fields(conn, iid, requester=_name("requester", True),
                                           recipient=_name("recipient", True))
                    code = "set"
                    undo = {"op": "set", "requester": prev["requester"] or "-", "recipient": prev["recipient"] or "-"}
                else:
                    raise ValueError("op 는 promote·demote·attach·detach·set 중 하나다")
            except ValueError as e:
                return _refused(400, str(e))
        finally:
            conn.close()
    except sqlite3.Error as e:
        if as_json:
            return 500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), ""
        return _db_fail(e)
    msg = req_card.toast_text(iid, code)
    if op == "promote" and extra.get("skipped"):
        # 건너뛴 번호가 알림에 안 보이면 되돌리기가 다 돌아온 줄 안다(Task 14 재리뷰 Minor 1)
        sk = extra["skipped"]
        msg += " · 못 단 이슈 " + ", ".join(f"#{n}" for n in sk[:5]) + (f" 외 {len(sk) - 5}건" if len(sk) > 5 else "")
    if as_json:
        return 200, json.dumps({"ok": True, "prev": prev, "msg": msg, "undo": undo, **extra}, ensure_ascii=False), ""
    loc = detail_loc(iid, back)
    return 200, "", loc + ("&" if "?" in loc else "?") + "rq=" + code + "#req"


PROMOTE_CARD_ACTION = "promotecard"   # 조각 `GET /issues/<id>/promotecard`(판 5 결함 7)
PROMOTE_HITS_MAX = 50                 # 카드가 보이는 걸린 자리 줄 — 나머지는 「외 N건」 한 줄


def _team_up_data(conn, iid, *, preview=False):
    """팀으로 올리기(이슈 #2294 판 C 3.6)의 상세 재료 — 합류하지 않은 콘솔이면 None(`teampromote` 를 싣지도 않는다).
    {"pending": `team_pending` 줄(사전) 또는 None, "offer": 카드를 낼 이슈인가, "preview": 카드 재료 또는 None,
    "error": 재료를 못 읽은 까닭, "undeployed": 그 까닭이 배포에서 빠진 규칙 파일인가}. 카드는 올라갈 차례 줄이 없거나 막혔을(`held`) 때만 낸다 — 기다리는 줄은 동기화
    스레드가 사람 확인 없이 올린다.

    `preview` 가 거짓(상세 첫 그림)이면 `teampromote.preview` 를 부르지 않는다 — 리포트 본문(최대 8 MiB 씩)을 모두
    읽어 `data:` 이미지를 세고, git 을 띄우는 `migrate.text_rules()` 를 돌고, 이슈 전체를 훑는다. 상세를 열 때마다
    그 값을 치르지 않게 카드는 조각(`render_promote_card`)이 채운다(판 5 결함 7)."""
    if tracker._teamsync(conn) is None:
        return None
    import teampromote   # 늦은 import — 합류한 콘솔에서만
    out = {"pending": None, "offer": False, "preview": None, "error": "", "undeployed": False}
    try:
        pend = conn.execute("SELECT state, error, new_id FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
        out["pending"] = dict(pend) if pend is not None else None
        out["offer"] = bool((pend is None or pend["state"] == "held") and teampromote.offer(conn, iid))
        if out["offer"] and preview:
            out["preview"] = teampromote.preview(conn, iid)
    except Exception as e:  # noqa: BLE001 — 규칙(site 의 개인 값 목록)·줄을 못 읽어도 상세는 선다(카드 자리에 까닭)
        print(f"[issues] 팀으로 올리기 재료 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
        import pubgate
        out["undeployed"] = isinstance(e, pubgate.ScrubMissing)
        out["error"] = str(e) if out["undeployed"] else _exc_line(e)
    return out


def _team_up_html(token, iid, back, data):
    """(머리 위 올라갈 차례 줄, 본문 열 맨 위 「팀으로 올리기」 카드). 재료가 없으면 둘 다 빈 글. 미리 보기를 셈하지
    않은 재료(상세 첫 그림)면 카드 자리는 조각 자리(`ui.frag`)다 — 제목만 서고 확인 폼은 조각이 미리 보기와 함께 낸다."""
    if not data:
        return "", ""
    note = ""
    pend = data["pending"]
    if pend is not None:
        if pend["state"] == "held":
            text, kind, label = f'팀으로 올리기가 막혔다 — {pend["error"] or "서버가 받지 않았다"}', "bad", "막힘"
        elif pend["new_id"]:
            text, kind, label = (f'팀 이슈 #{int(pend["new_id"])} 로 올라가는 중 — 서버에 닿으면 이어서 올라간다',
                                 "warn", "올라갈 차례")
        else:
            text, kind, label = "팀 이슈로 올라갈 차례 — 서버에 닿으면 올라간다", "warn", "올라갈 차례"
        note = ('<div class="card moved-note"><div class="card-head">'
                f'<span class="card-title">{ui.icon("schedule")} {ui.esc(text)}</span>'
                f'{ui.pill(kind, label)}</div></div>')
    if not data["error"] and data["preview"] is None and data.get("offer"):
        path = f"/issues/{int(iid)}/{PROMOTE_CARD_ACTION}?" + urllib.parse.urlencode({"back": back or ""})
        return note, ui.frag(path, "팀으로 올리기", "upload")
    return note, _promote_card_html(token, iid, back, data)


def _promote_card_html(token, iid, back, data):
    """「팀으로 올리기」 카드 한 장 — 재료 실패면 까닭 상자, 미리 보기가 없으면 빈 글. 걸린 자리는
    `PROMOTE_HITS_MAX` 줄까지 보이고 나머지는 「외 N건」 한 줄이다(머리 알약은 모든 수)."""
    if data["error"]:
        fix = ("배포(설치)가 이 파일을 싣지 않았다. 관제소를 다시 배포하거나 설치한 뒤 다시 열어라."
               if data.get("undeployed") else
               "개인 값 규칙(site 의 migrate.personal_values)이나 DB 를 확인한 뒤 다시 열어라.")
        return ('<div class="card">'
                + ui.alert("팀으로 올리기 카드를 그리지 못했다", data["error"], f"아무것도 올리지 않았다 — {fix}")
                + '</div>')
    p = data["preview"]
    if p is None:
        return ""
    counts = (f'로그 {p["logs"]} · 결정 {p["decisions"]} · 리포트 {p["reports"]}'
              f'(data: 이미지 {p["report_data_images"]}) · 첨부 {p["files"]}({p["file_bytes"] / 1024:.1f}KB)'
              f' · 보낼 커밋 {p["commits_send"]} · 남길 커밋 {p["commits_keep"]}')
    hits = ""
    if p["hits"]:
        shown, more = p["hits"][:PROMOTE_HITS_MAX], len(p["hits"]) - PROMOTE_HITS_MAX
        hits = ('<details class="fold-inline"><summary>' + ui.pill("warn", f'개인 값·고객사 이름이 걸린 자리 {len(p["hits"])}')
                + '</summary><ul>' + "".join(f"<li>{ui.esc(h)}</li>" for h in shown) + '</ul>'
                + (f'<p class="meta">외 {more}건</p>' if more > 0 else "") + '</details>')
    return ('<div class="card team-promote"><div class="card-head">'
            f'<span class="card-title">{ui.icon("upload")} 팀으로 올리기</span>'
            f'{ui.pill("idle", "개인 이슈")}</div>'
            f'<p class="meta">함께 올라갈 것 — {counts}</p>' + hits
            + '<p class="meta">되돌릴 수 없다 — 서버에 새 팀 이슈를 만들어 기록을 붙이고, 이 번호는 그 팀 이슈를 가리키는 '
              '안내 행이 된다. 세션이 살아 있으면 그 세션이 새 번호로 이어 간다.</p>'
            f'<form action="{ui.base()}/issues/{int(iid)}/promote" method="post">'
            f'{ui.hidden("token", token)}{ui.hidden("back", back)}{ui.hidden("confirm", "1")}'
            '<button type="submit" class="btn sm"'
            + ui.tip("이 이슈를 팀 이슈로 올린다 — 되돌릴 수 없다")
            + f'>{ui.icon("upload")} 팀으로 올리기</button></form></div>')


def render_promote_card(token, iid, back):
    """`GET /issues/<id>/promotecard` — 「팀으로 올리기」 카드 조각(판 5 결함 7). 읽기만 한다(열람으로 세지 않는다).
    미리 보기(`teampromote.preview`)는 여기서만 셈한다. 카드를 낼 이슈가 아니면(합류 안 함·봉함·팀 조건 없음·기다리는
    줄) 200 + 빈 글 — `web/frag.js` 가 자리를 걷는다. 없는 이슈는 404, DB 실패는 500(frag.js 의 「불러오지 못했다」)."""
    back = safe_back(back)
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, "없는 이슈다"
            data = None if migrate.sealed_link(conn, iid) else _team_up_data(conn, iid, preview=True)
        finally:
            conn.close()
    except sqlite3.Error as e:
        print(f"[issues] 팀으로 올리기 조각 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
        return 500, ui.esc(f"팀으로 올리기 카드를 못 읽었다 — {_exc_line(e)}")
    if not data:
        return 200, ""
    return 200, _promote_card_html(token, iid, back, data)


def handle_promote(iid, form):
    """POST /issues/<id>/promote — 사람 확인 팀으로 올리기(이슈 #2294 판 C 3.6 「쌓인 개인 이슈 올리기」).

    이슈 상세의 「팀으로 올리기」 카드(폼 토큰 + `confirm=1`)와 사람 터미널의 `bin/issue promote <번호> --yes` 가 같이
    쓴다. `teampromote.refusal` 이 빈 값일 때만 `teampromote.promote` 를 부른다 — 출처에 세션이 실린 요청(CLI 의
    `X-Watchdog-Session`)은 거절, 산 세션은 거절 까닭이 아니다(이슈 #20080). 성공은 302 → 새 팀 이슈.

    끊긴 올리기(`TeamPromoteBroken`)는 500 이 아니다 — 줄이 남아 서버에 닿으면 동기화 스레드가 이어서 올리므로
    `teampromote._broken` 으로 줄 상태를 적고 이 이슈 상세로 302 한다(머리 줄이 「서버에 닿으면 이어서 올라간다」).
    DB 실패는 `_db_fail`, 그 밖의 예외도 오류 화면(200)으로 낸다 — 앞서 보낸 것은 서버에 남고 다시 누르면 이어진다."""
    back = safe_back(_f(form, "back"))
    try:
        rows = sessguard.registry_rows()
    except sessguard.RegistryError:
        rows = None                       # 거절 까닭은 `refusal` 이 쓴다
    import teampromote   # 늦은 import — teampromote 는 동기화 모듈을 싣는다
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues"), ""
            why = teampromote.refusal(conn, iid, confirmed=_f(form, "confirm") == "1", src=tracker._src_now(),
                                      registry_rows=rows)
            if why:
                return 400, ui.page("이슈", ui.alert("팀으로 올리지 않았다", why, "아무것도 보내지 않았다.")
                                    + _back_card(iid), active="/issues"), ""
            try:
                new_id = teampromote.promote(conn, iid)
            except teampromote.TeamPromoteBroken as e:
                teampromote._broken(conn, iid, e)
                teampromote.mark_confirmed(conn, iid, "card")        # 사람이 확인했다 — 산 세션을 기다리지 않는다
                return 200, "", detail_loc(iid, back)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    except Exception as e:  # noqa: BLE001 — 몸통의 뜻밖 실패도 화면으로(콘솔의 「내부 오류」 500 으로 묻지 않는다)
        print(f"[issues] 팀으로 올리기 실패(#{iid}): {_exc_line(e)}", file=sys.stderr, flush=True)
        return 200, ui.page("이슈", ui.alert("팀으로 올리기가 멈췄다", _exc_line(e),
                                             "앞서 보낸 것은 서버에 남는다 — 다시 누르면 이어서 올라간다.")
                            + _back_card(iid), active="/issues"), ""
    return 200, "", detail_loc(new_id, back)


def handle_pin(iid, form):
    """POST /issues/<id>/pin — PIN 토글(이슈 #70 8항). 성공은 302 → 이 이슈
    상세(머리 버튼이 바뀐 상태가 곧 확인이다). 차례별 보기의 길게 누르기 시트(`back=flow`, 이슈 #20011)에서 누르면
    흐름 목록(`/issues`)으로 돌아온다 — 고정 구획에 선 행이 곧 확인이다(`flow.back_loc`).

    `on`(이슈 #20011): 시트는 토글이 아니라 뜻을 보낸다. 시트의 「고정 해제」는 사슬 구성원 any(`_pinned`)로 보이는데, 표시
    행 자신만 토글하면 숨은 구성원이 고정인 사슬에서는 오히려 표시 행까지 고정되어 그 행이 고정 구획을 영영 못 빠진다(리뷰
    재현). 그래서 `on=0` 은 그 행의 고정 구성원을 전부 푼다(`tracker.unpin_chain`), `on=1` 은 이
    이슈를 고정한다(이미 고정이면 그대로). `on` 이 없으면 종전 토글이다 — 상세 머리 PIN 단추가 그 길이다."""
    import flow     # 함수 안 — flow → merge_queue → batch → issues 순환
    back = safe_back(_f(form, "back"))
    loc = flow.back_loc(form) or detail_loc(iid, back)
    on = _f(form, "on")
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            if on == "0":
                tracker.unpin_chain(conn, iid)
            elif on == "1":
                tracker.set_pinned(conn, iid, 1)
            else:
                tracker.set_pinned(conn, iid, 0 if row.get("pinned") else 1)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", loc


def handle_asker(iid, form):
    """POST /issues/<id>/asker — 누가 바랐나 손 옮기기(이슈 #20259 설계 4.2). 폼 `to=me|auto`, `back`.

    사람 손(`disposition.by_hand`)만 받는다 — 세션의 `issue-*`·`bin/console post` 는 403 거절 화면이고 아무것도 안
    쓴다(세션이 제 이슈를 사람 쪽에 올리면 가르기가 무너진다). 없는 이슈 404, `to` 가 `ASKERS` 밖이면 400. 값이 실제로
    바뀐 때만 로그 한 줄(`tracker.ASKER_LINE`)을 남긴다. 성공은 `handle_pin` 처럼 `flow.back_loc` 아니면 이 상세.

    `chain=1`(판 C — 목록 판·시트·상세 ⋯ 의 줄)이면 그 이슈를 진 목록 행의 구성원 모두를 옮긴다 — 차례별 목록의 행은 구성원이 모두
    `auto` 일 때만 세션이 연 쪽이므로(`tracker.collapse_chains`) 한 이슈만 옮기면 행이 안 움직인다. `ids=a,b`(되돌리기)는 그 사슬 구성원 가운데
    그 번호만 옮긴다 — 섞여 있던 사슬을 옮긴 뒤 되돌려도 처음 값으로 돌아간다. `fmt=json`(동작 판, web/flow.js)이면 `_state_json` 꼴로
    답하고 `undo` 는 실제로 바뀐 번호를 반대쪽으로 되돌리는 칸이다(바뀐 것이 없으면 없다)."""
    import flow     # 함수 안 — flow → merge_queue → batch → issues 순환
    as_json = _f(form, "fmt") == "json"
    if not disposition.by_hand():
        if as_json:
            return _state_refused(iid, True, 403, "세션은 목록 갈래를 옮기지 못한다", "사람이 화면에서만 옮긴다 — 아무것도 바꾸지 않았다.")
        return 403, ui.page("이슈", ui.alert(
            "세션은 목록 갈래를 옮기지 못한다",
            f"#{iid} 의 누가 바랐나는 사람이 화면에서만 옮긴다 — 아무것도 바꾸지 않았다(이슈 #20259).",
            "세션이 제 이슈를 사람 쪽에 올리면 가르기가 무너진다 — 사람에게 결정 카드로 물어라")
            + _back_card(iid), active="/issues"), ""
    to = _f(form, "to")
    only = {int(x) for x in _f(form, "ids").split(",") if x.strip().isdigit()}
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                if as_json:
                    return _state_refused(iid, True, 404, "없는 이슈다", "아무것도 바꾸지 않았다.")
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            if to not in tracker.ASKERS:
                if as_json:
                    return _state_refused(iid, True, 400, "옮기지 않았다", f"누가 바랐나 값이 아니다: {to!r}")
                return 400, ui.page("이슈", ui.alert("옮기지 않았다", f"누가 바랐나 값이 아니다: {to!r}",
                                                     "me 나 auto 만 받는다 — 아무것도 바뀌지 않았다.")
                                    + _back_card(iid), active="/issues"), ""
            ids = [iid]
            if _f(form, "chain") == "1" or only:
                ids = [m["id"] for m in tracker.row_members(conn, iid)] or [iid]
                if only:
                    ids = [m for m in ids if m in only]
            moved = [m for m in ids if tracker.set_asker(conn, m, to, line=tracker.ASKER_LINE[to], commit=False)]
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _state_db_fail(e, as_json)
    if as_json:
        name, to_name = ("내 목록이", "내 목록으로") if to == "me" else ("세션이 연 이슈", "세션이 연 이슈로")
        if not moved:
            return _state_json(200, True, f"— 이미 {name}다")
        said = f"— {to_name} 옮겼다" + (f"(사슬 {len(moved)}건)" if len(moved) > 1 else "")
        return _state_json(200, True, said, undo={"to": "auto" if to == "me" else "me", "ids": ",".join(map(str, moved))})
    return 200, "", flow.back_loc(form) or detail_loc(iid, safe_back(_f(form, "back")))


def handle_pin_order(form):
    """POST /issues/pin-order — 차례별 보기 고정 구획의 끌기 저장(이슈 #20011, `web/pinsort.js`). `ids` 는 고정 구획 행의
    이슈 번호 차례(`,` 이음)이고 `pin_rank` 만 쓴다(rank 불변 — `tracker.pin_order`). fetch 전용이라 `handle_reorder` 와
    같은 평문 계약이다: 성공 200 'ok', 거절 400 'bad ids', DB 오류 500."""
    ids = [s for s in _f(form, "ids").split(",") if s]
    try:
        conn = tracker.connect()
        try:
            if not tracker.pin_order(conn, ids):
                return 400, "bad ids", ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, str(e) or e.__class__.__name__, ""
    return 200, "ok", ""


def handle_move(iid, form):
    """POST /issues/<id>/move — 「내가 할 일」 옮기기·되돌리기(이슈 #20152 판 1). 몸통은 `mineact.handle_move`(답은 늘 JSON)."""
    import mineact                      # 늦은 import — 다른 위임 핸들러(`handle_recheck`)와 같은 꼴
    return mineact.handle_move(iid, form)


def handle_week(iid, form):
    """POST /issues/<id>/week — 「내가 할 일」 매주 하는 일 쓰기(이슈 #20152 판 3). 몸통은 `mineweekact.handle_week`(fmt=json 이면 JSON)."""
    import mineweekact                  # 늦은 import — `handle_move` 와 같은 꼴
    return mineweekact.handle_week(iid, form)


def handle_seen(iid, form):
    """POST /issues/<id>/seen — 다음 할 일 「봤음」(이슈 #1327 결정 28). 몸통은 `next_view.handle_seen`."""
    import next_view                    # 늦은 import — next_view 가 이 모듈을 import 한다
    return next_view.handle_seen(iid, form)


def handle_recheck(iid, form):
    """POST /issues/<id>/recheck — 다시 챙길 날 넣기·지우기·되돌리기(이슈 #20147). 몸통은 `recheck_view.handle_post`."""
    import recheck_view                 # 늦은 import — recheck_view 가 이 모듈을 import 한다
    return recheck_view.handle_post(iid, form)


def handle_watch(iid, form):
    """POST /issues/<id>/watch — 이 일 지켜보기 켜기·끄기·되돌리기(이슈 #20791). 몸통은 `livewatch_view.handle_post`."""
    return livewatch_view.handle_post(iid, form)


def handle_resv(iid, form):
    """POST /issues/<id>/resv — 예약 걸기·변경·취소(이슈 #20018 판 4). 몸통은 `resv_view.handle_post`."""
    import resv_view                    # 늦은 import — resv_view 가 이 모듈을 import 한다
    return resv_view.handle_post(iid, form)


def _low_action(iid, form, act):
    """`lower`·`restore` 몸통(이슈 #20268) — 이슈가 있는지 보고 `issuelow.act_all`(세션이 있는 PC 마다)을 부른 뒤 PC 마다의 답을 기록 한 줄로 남긴다. 아무 데도 안 들었으면 안 남긴다. 성공은 302 → 흐름 목록이나 상세,
    사용자 systemd 가 없는 머신이면 400 안내(아무것도 안 바꾼다)."""
    import flow                         # 함수 안 — flow → merge_queue → batch → issues 순환
    import issuelow
    loc = flow.back_loc(form) or detail_loc(iid, safe_back(_f(form, "back")))
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues"), ""
            got = issuelow.act_all(act, conn, iid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    except sessguard.RegistryError as e:
        got = {"ok": False, "msg": f"세션이 어느 PC 에 있는지 못 읽었다 — {e}"}
    if got["ok"] or got.get("maybe"):
        try:
            conn = tracker.connect()
            try:
                tracker.add_log(conn, iid, f"[{'낮추기' if act == 'lower' else '되돌리기'}] {got['msg']}")
            finally:
                conn.close()
        except sqlite3.Error as e:
            return _db_fail(e)
    if not got["ok"]:
        verb, dark = ("낮췄", "낮추") if act == "lower" else ("되돌렸", "되돌리"), got.get("maybe")
        return 400, ui.page("이슈", ui.alert(f"{verb[0]}는지 모른다" if dark else f"{verb[1]}지 못했다", got["msg"],
                                            "닿으면 스스로 다시 되돌린다." if got.get("again") else "" if dark else "아무것도 바꾸지 않았다.") + _back_card(iid), active="/issues"), ""
    return 200, "", loc


def handle_lower(iid, form):
    """POST /issues/<id>/lower — 이 이슈 실행을 남는 CPU 로만 돌게 한다(이슈 #20268). 몸통은 `issuelow.lower`."""
    return _low_action(iid, form, "lower")


def handle_restore(iid, form):
    """POST /issues/<id>/restore — 낮춤을 되돌린다(이슈 #20268). 몸통은 `issuelow.restore`."""
    return _low_action(iid, form, "restore")


def handle_archive(iid, form):
    """POST /issues/<id>/archive — 기한부 보관(이슈 #712 태스크 B).

    돌아가는 곳은 `detail_loc` 이 아니라 `back` 이다 — 목록에서 누른 것이고, 누르는 순간 그 행은 목록에서 사라지므로
    상세로 튕기면 사람이 훑던 자리를 통째로 잃는다.

    **기한이 오늘 이하면 거절한다.** 가시성 규칙이 `archived_until > 오늘`
    이라, 오늘로 잡으면 보관한 바로 그 순간 이미 돌아온 것이 된다 — 사람은
    치웠다고 믿는데 화면엔 그대로 있다. 조용히 넘기지 않고 400 으로 내는
    이유가 그것이다: 조용한 성공은 "보관했다"는 **거짓 기억**을 남긴다.
    판정은 `tracker.archive` 한 곳이 하고 여기서는 그 실패를 화면 말로
    옮기기만 한다 — 날짜 규칙을 두 벌로 적으면 CLI 와 화면이 갈린다.

    `fmt=json`(동작 판, 이슈 #20145 판단 42)이면 상태 폼과 같은 꼴(`_state_json`)로 답한다 — 되돌리기는 해제(`undo_to`)다."""
    back = safe_back(_f(form, "back"))
    until = _f(form, "until").strip()
    as_json = _f(form, "fmt") == "json"
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                if as_json:
                    return _state_refused(iid, True, 404, "없는 이슈다", "아무것도 바꾸지 않았다.")
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            if not tracker.archive(conn, iid, until):
                if as_json:
                    return _state_refused(iid, True, 400, "보관하지 못했다", "돌아올 날은 내일 이후여야 한다. 아무것도 바꾸지 않았다.")
                return 400, ui.page(
                    "이슈",
                    ui.alert("보관하지 못했다",
                             f"기한이 받아들여지지 않았다: {until!r}",
                             "돌아올 날은 내일 이후의 YYYY-MM-DD 여야 한다 — "
                             "오늘로 잡으면 보관한 순간 이미 돌아온 것이 된다.")
                    + _back_card(iid), active="/issues"), ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _state_db_fail(e, as_json)
    if as_json:
        return _state_json(200, True, f"보관했다 — {until[5:]} 에 돌아온다", archived=True, undo={},
                           undo_to=ui.addr(f"/issues/{iid}/unarchive"))
    return 200, "", back


def handle_unarchive(iid, form):
    """POST /issues/<id>/unarchive — 기한 전에 손으로 꺼낸다(이슈 #712
    태스크 B). 「나중에 꺼낼 수 있으면 좋겠다」가 원래 요구였으므로 기한만이
    유일한 출구이면 안 된다 — 그러면 보관은 되돌릴 수 없는 버림이 된다.

    돌아가는 곳은 `back` 이다(handle_archive 와 같은 계약) — 보관함에서
    누르는 것이 보통이고, 꺼낸 행은 그 화면에서 사라진다. `stay=1`(이슈 상세 설정의 「보관」 줄)이면 그 이슈에 머문다.

    `fmt=json`(동작 판, 이슈 #20145)이면 `_state_json` 꼴이다. 되돌리기는 앞 기한으로 다시 보관이고, 그 기한이 이미 지났으면 없다
    (`tracker.archive` 가 받지 않는다). 보관 중이 아니었으면 그새 바뀐 것이라 409 다."""
    back = safe_back(_f(form, "back"))
    if _f(form, "stay") == "1":
        back = detail_loc(iid, back)
    as_json = _f(form, "fmt") == "json"
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                if as_json:
                    return _state_refused(iid, True, 404, "없는 이슈다", "아무것도 바꾸지 않았다.")
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            was = row.get("archived_until") or ""
            if not tracker.unarchive(conn, iid) and as_json:
                return _state_refused(iid, True, 409, "그새 바뀌었다", "보관 중이 아니다. 아무것도 바꾸지 않았다.")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _state_db_fail(e, as_json)
    if as_json:
        later = was > tracker.today_str()
        return _state_json(200, True, "보관을 풀었다", archived=False, undo={"until": was} if later else None,
                           undo_to=ui.addr(f"/issues/{iid}/archive") if later else None)
    return 200, "", back


def handle_owner(iid, form):
    """POST /issues/<id>/owner — 처리 주체 확정(이슈 #200, 제안 카드 두 버튼
    + 상세 편집 select 가 공유하는 경로). 값이 `("me", "claude")` 밖이면
    400(0-길이·"x" 등 조작 제출) — `tracker.update` 는 `owner=""`(허용값)도
    조용히 성공으로 받으므로 '미정으로 되돌리기'와 '조작값'을 여기서
    갈라야 한다. `tracker.update` 가 owner_hint 도 함께 지운다(비어 있지
    않은 owner 저장 계약)."""
    back = safe_back(_f(form, "back"))
    owner = _f(form, "owner")
    if owner not in ("me", "claude"):
        return 400, ui.page(
            "이슈",
            ui.alert("처리 주체를 정하지 못했다",
                     f"값이 허용 목록 밖이다: {owner!r}",
                     f"직접 또는 {tracker.owner_labels()['claude']}만 고를 수 있다.")
            + _back_card(iid), active="/issues"), ""
    try:
        conn = tracker.connect()
        try:
            tracker.update(conn, iid, owner=owner)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", detail_loc(iid, back)


def _held_session_refusal(conn, iid, row):
    """「위임대기」 판을 세션 손(`disposition.session_hand`)이 띄우거나 풀려 하면 409 화면, 아니면 None(이슈 #1963).

    손 발사(`handle_session_launch`)가 쓰는 거절이다 — 세션이 그 라우트를 부르면 표식을 비껴가지 못하게 막는다. 사람이 결정 카드에서
    그 번호의 띄우기를 승인했으면(`launchmode.launch_ok`, 이슈 #20693) 지나가고, 승인은 뜬 뒤 `_mark_doing` 이 쓴다."""
    if not (disposition.is_held(row) and disposition.session_hand()) or launchmode.launch_ok(conn, iid):
        return None
    return 409, ui.page("이슈", ui.alert(
        "세션은 이 이슈를 띄우지 못한다", disposition.session_refusal(iid), disposition.SESSION_REFUSAL_HINT)
        + _back_card(iid), active="/issues"), ""


def handle_owner_hint_api(iid, why):
    """POST /issues/<id>/owner-hint — 분류 제안 세션이 부르는 CLI 평문 경로
    (`bin/issue-owner-hint`, 이슈 #200). merge-request 와 같은 계약(헤더
    토큰·쿼리 파라미터·본문 없음), (code, 평문) 반환.

    `why` 는 이유 한 줄 — 없어도 제안은 유효하다(빈 문자열은 로그 문구에만
    반영, 400 으로 거절하지 않는다). 거절은 `tracker.set_owner_hint` 사유
    그대로(없는 이슈·완료·이미 처리 주체 있음). 성공하면 결정 로그에
    `[위임 제안] <이유>` 를 남긴다 — **이 접두는 상세 화면 제안 카드(Task 3)
    와의 계약**이니 바꾸지 마라. add_log 실패는 격리한다(제안 자체는 이미
    커밋됐다 — handle_parent 의 set_parent-후 로그 관용과 같은 이유로,
    로그 실패를 외피로 접으면 "아무것도 안 됐다"가 거짓말이 된다)."""
    try:
        conn = tracker.connect()
        try:
            err = tracker.set_owner_hint(conn, iid)
            if err is None:
                hint = (why or "")[:200]
                try:
                    tracker.add_log(conn, iid,
                                    f"[위임 제안] {hint}" if hint
                                    else "[위임 제안]")
                except sqlite3.Error:
                    pass
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장 중 오류: {e}"
    if err:
        return 400, err
    return 200, f"hinted #{iid}"


# ── 병합(이슈 #70 3항) ──────────────────────────────────────────────────
# 재해석(이슈 #55)과 같은 구조다: 화면 버튼 → once 세션 발사 → 세션이 CLI 로
# 산출물을 등록. 다른 점은 서버 API(merge_register)가 원본 완료 처리와 롤백
# 박제까지 원샷으로 한다는 것 — 세션이 원본들을 하나씩 닫게 하면 중간 실패가
# "반쯤 닫힌 병합"을 만든다.

def handle_merge_api(srcs, title, body):
    """POST /issues/merge — 병합 세션이 부르는 CLI 평문 경로(`bin/issue-merge`).
    (code, 평문). 등록 + 원본 완료 처리 + 롤백 박제를 한 번에 한다."""
    ids = [s.strip() for s in (srcs or "").split(",") if s.strip()]
    # 출처(이슈 #619 A2) — 이 라우트는 CLI 평문 계약 전용이다(브라우저 폼이
    # 없다). 생성이 `tracker.merge_register` 안쪽이라 `src=` 를 못 넘기므로
    # 스레드에 심는다. 헤더를 못 실은 옛 `bin/issue-merge` 가 오면 요청 층이
    # `web` 을 심어 두는데, 그건 사실이 아니라 여기서 고친다.
    if tracker.src_kind_now() != "cli":
        tracker.set_src("cli", "issue-merge")
    try:
        conn = tracker.connect()
        try:
            new_id, err = tracker.merge_register(conn, ids, title, body or "")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, (f"저장 중 오류({e}) — 일부만 반영됐을 수 있다, "
                     "관제소 목록에서 확인해라")
    if err:
        return 400, err
    return 200, f"merged #{new_id} — {OPS_SVC_BASE}/issues/{new_id}"


def handle_merge_rollback(iid, form):
    """POST /issues/<id>/merge-rollback — 병합 카드의 롤백 버튼. 원본 복원 +
    병합 이슈 삭제. 성공 302 → 목록(이 이슈는 더 없다)."""
    try:
        conn = tracker.connect()
        try:
            restored, err = tracker.merge_rollback(conn, iid)
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _team_locked_fail(iid, e)
    except sqlite3.Error as e:
        return _db_fail(e)
    if err:
        if restored is None:
            # 아무것도 안 바뀐 거절(병합 기록 없음 등)
            return 200, ui.page(
                f"이슈 #{iid}",
                ui.alert("롤백하지 못했다", err) + _back_card(iid),
                active="/issues"), ""
        # 원본 복원은 이미 커밋됐다 — "아무것도 안 됨"으로 접으면 거짓
        # (handle_update 의 link_err 갈래와 같은 계약).
        return 200, ui.page(
            f"이슈 #{iid}",
            ui.alert("롤백이 반만 됐다", err,
                     "원본 이슈들은 이전 상태로 돌아갔다 — 이 병합 이슈만 "
                     "남아 있으니 롤백을 다시 누르거나 삭제해라.")
            + _back_card(iid), active="/issues"), ""
    # 병합 이슈에 딸린 파일 정리 — tracker.delete 가 행만 지운다(관례).
    issue_report.delete_all_files(iid)
    issue_file.delete_all_files(iid)
    return 200, "", "/issues"


# ── 분류 제안(이슈 #200) ────────────────────────────────────────────────
# reinterpret·병합과 같은 구조다: 화면 버튼 → once 세션 발사 → 세션이 CLI
# (bin/issue-owner-hint)로 제안(owner_hint)만 남긴다. 설계 원칙: **제안은
# 어떤 경우에도 발사를 일으키지 않는다** — 큐(owner='claude')는 사람이
# 제안 카드에서 [위임 확정]을 눌러야 들어간다. 이 once 세션 자체가 쓰는
# 유일한 쓰기 경로도 raw CLI(handle_owner_hint_api)뿐이다.

def handle_file_delete(iid, fid, form):
    """첨부 한 건 삭제(행 + 파일) — handle_report_delete 와 같은 계약."""
    loc = f"/issues/{iid}"
    try:
        conn = tracker.connect()
        try:
            issue_file.delete(conn, iid, fid)
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _team_locked_fail(iid, e)
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", loc


# 재개 대기 표식(1회성) — push 는 batch.resume_on_push, merge 는 머지 워커
# (batch.resume_on_merge, 이슈 #262)가 발사 시점에 뗀다. 결정 재개 표식
# (tracker.WAIT_DECISION_TAG, 이슈 #580)은 batch.resume_on_decision 의 선점
# (발사 직전의 선점이 기본이고, 발사 없이 떼는 대리기록 `user-via-session`
# 답과 닫힌 이슈 갈래도 같은 선점이다)·_mark_doing·완료 전이가 뗀다. 판 밖 발사
# 대기 표식(tracker.WAIT_SLOT_TAG, 이슈 #768)은 batch.resume_on_slot 이 발사
# 직전에 뗀다. 계정 여유와 API 자리 대기 표식(tracker.LINE_TAGS, 이슈 #20259·#20731)은
# batch.resume_on_acct·_mark_doing·완료 전이가 뗀다. 다른 PC 대기 표식(tracker.WAIT_PC_TAG, 이슈 #20676)은
# farwait 가 뗀다. 사슬 승계에서는 모두 벗긴다(_strip_wait) — 부모의 대기가
# 자식으로 번지면 이벤트 한 번에 여러 판이 동시에 깨어난다. 완료 전이가 떼는
# 집합(tracker.WAIT_TAGS_DROPPED_ON_DONE)과 같아야 한다
# (tests/test_done_strips_wait_tags.py 가 잰다).
WAIT_TAGS = ("wait:push", "wait:merge", tracker.WAIT_DECISION_TAG,
             tracker.WAIT_SLOT_TAG, *tracker.LINE_TAGS, tracker.WAIT_PC_TAG)

# 판 밖 발사 표식(이슈 #768) — 이 이슈가 `issue-new --now` 경로로 들어왔다는
# 뜻이다. 재귀 금지·동시 상한·대기 재개가 이 태그로 이슈를 고르고, 사람도
# 목록에서 거를 수 있다. 자식은 물려받지 않는다(_strip_wait·handle_followup)
# — 물려받으면 사람이 나중에 띄운 후속 세션이 재귀 금지에 걸리고 상한에 섞인다.
# 예외 하나(handle_handoff_api, 접면 리뷰 F2·최종 리뷰 FR-M3)는 부모가
# 판 밖 발사이고 자식을 **기계가 띄울** 경우다 — 대기 표식(wait:push·
# wait:merge)을 물고 사람이 없는 tick 을 기다리거나, 이 호출 안에서
# 곧바로 발사되거나(do_launch) — 둘 다 사람 손 없이 뜬다.
# 대기도 즉시 발사도 없는 등록만 되는 자식(둘 다 아니다)은 물려받지 않는다
# — 사람이 나중에 볼 보통 후속과 처지가 같다.
#
# 정의 자리는 `tracker.SPAWN_TAG`(이 값의 재노출)다 — tracker 의 코드
# (`merge_register`)도 이 이름을 읽는데 tracker 는 issues 를 import 할 수 없다.
SPAWN_TAG = tracker.SPAWN_TAG
ASKED_TAG = tracker.ASKED_TAG
SPAWN_TAGS = tracker.SPAWN_TAGS


def _strip_wait(tags):
    """사슬 승계용 태그열 — 재개 대기 표식(WAIT_TAGS)과 판 밖 발사 표식을 벗긴다.
    조정 표식(이슈 #841)도 벗긴다 — 조각이 또 조정 이슈가 되면 안 된다.
    조수 표식(이슈 #20111)도 벗긴다 — 후속이 닫히지 않는 둘째 조수로 뜬다. 임시 조수 표식도 같다(판 3).
    띄우지 말라고 넘긴 표식(이슈 #1481)도 벗긴다 — 그 판에서 넘긴 일이 그 판의 멈춤을 물려받지 않는다.
    판 밖 후속 표식(이슈 #1799)도 벗긴다 — 판 밖 후속의 보통 후속·분할 판은 그 판 밖 이슈의 다음 판이라, 물려받으면 제
    트랙에서 떨어져 나간다. `--outside` 자식의 표식은 `handle_handoff_api` 가 따로 단다.
    위임 처분 보류 표식(`위임대기`, 이슈 #1963)도 벗긴다 — 그 표식은 저녁 알림이 그 이슈를 보이고 「위임대기」가 풀릴 때까지의 것이다.
    풀릴 때 띄우라는 표식(`위임발사`, 이슈 #20794)도 같다."""
    return ",".join(t for t in (tags or "").split(",")
                    if t and t not in WAIT_TAGS and t not in SPAWN_TAGS
                    and t != tracker.COORD_TAG and t != secretary_ledger.TAG and t != secretary_ledger.TEMP_TAG
                    and t != tracker.NO_LAUNCH_TAG
                    and t not in (tracker.OUTSIDE_TAG, tracker.DISPOSE_HOLD_TAG, tracker.DISPOSE_LAUNCH_TAG))


def _is_spawned(row):
    """`issue-new --now` 로 들어온 이슈인가(`판밖발사`·`요청발사` 태그, 이슈 #768·#20432). 쉼표로 쪼갠
    태그 전체를 비교한다 — 부분 문자열로 재면 남의 태그를 잡는다."""
    return bool(set(SPAWN_TAGS) & set((row["tags"] or "").split(",")))


def _is_asked(row):
    """바로 띄우는 이슈가 사람이 바란 일인가(이슈 #20432) — 발사 값·기록 머리·표식이 이것으로 갈린다.

    표식이 이미 있으면 표식이 답이다. 자리를 기다렸다 뜨는 길(`batch.resume_on_slot`)이 처음 정한 값과 같은 값으로
    띄우게 — 그 사이 사람이 목록 갈래를 옮겨도 발사 값은 안 바뀐다. 표식이 없으면(첫 판정) 누가 바랐나(`tracker.is_auto`)다."""
    tags = (row["tags"] or "").split(",")
    if ASKED_TAG in tags:
        return True
    return SPAWN_TAG not in tags and not tracker.is_auto(row)


def _spawn_tag(row):
    """바로 띄울 때 달 표식 — 사람이 바란 일이면 `요청발사`, 세션이 찾은 것이면 `판밖발사`."""
    return ASKED_TAG if _is_asked(row) else SPAWN_TAG


def _wait_kind(tags):
    """태그에 실린 대기 축 — 'push' | 'merge' | ''(없음). 둘 다 있으면 push
    (더 늦은 이벤트가 판을 연다)."""
    parts = (tags or "").split(",")
    if "wait:push" in parts:
        return "push"
    if "wait:merge" in parts:
        return "merge"
    return ""


def _next_pan_wait(conn, nxt, iid):
    """발사문에 실을 다음 판의 대기 축(이슈 #1016 D4) — 다음 판이 **이 이슈에 이어진**
    판(자식, 또는 이 이슈를 확정 선행으로 건 후행 — 이슈 #1184)일 때만 그 판의
    `_wait_kind`, 아니면 ''. 머지 재개가 그 둘만 깨우므로(`batch.merge_waiters`)
    이어지지 않은 형제는 이 판의 머지로 안 뜬다 — 그 판에 "머지가 끝나면 뜬다"를
    말하면 거짓이다."""
    if not nxt:
        return ""
    if nxt["parent_id"] != iid and not conn.execute(
            "SELECT 1 FROM issue_dep WHERE issue_id=? AND dep_id=? AND proposed=0",
            (nxt["id"], iid)).fetchone():
        return ""
    return _wait_kind(nxt["tags"])


def _parent_pids(conn, parent_id):
    """자식이 물려받을 부모의 프로젝트 id 목록 — 만들기의 `projects` 인자로 넘긴다(이슈 #2294 판 C 3.6)."""
    return [p["id"] for p in tracker.projects_of_issue(conn, parent_id)]


def _inherit_child(conn, parent_id, new_id, wait_push=False, wait_merge=False):
    """자식 이슈에 필요 시 `wait:push` / `wait:merge` 태그를 얹는다(태그 자체는 create 시점 승계) — handoff(후속)·
    split(분할)이 공유. 부모의 프로젝트 연결은 만들 때 `projects=_parent_pids(…)` 로 넘긴다(이슈
    #2294 판 C 3.6). sqlite3.Error 는 호출자에게 올라간다(등록-후-실패 처리는 호출자 계약)."""
    add = ([t for t, on in (("wait:push", wait_push), ("wait:merge", wait_merge))
            if on])
    if add:
        new_row = tracker.get(conn, new_id)
        tags = tracker.norm_tags(
            ",".join([new_row["tags"]] + add) if new_row["tags"]
            else ",".join(add))
        tracker.update(conn, new_id, tags=tags)


def _spawn_child(conn, parent_row, title, body="", wait_push=False, size=None,
                 wait_merge=False):
    """부모 밑 자식 이슈 생성 + 태그·프로젝트 승계 — handoff 생성부의 헬퍼화,
    분할 실행(이슈 #115 §5)이 같은 계약으로 쓴다. 생성 실패는 None.
    create 는 즉시 commit 이라(merge_register 와 같은 다단 커밋 골격) 호출자는
    이후 실패를 '아무것도 안 됐다'로 접지 말 것 — 재시도가 중복을 만든다.

    승계 태그에서 `wait:*` 는 벗긴다 — 재개(resume_on_push/merge)의 1회성
    표식이라, 순차 생성에서 직전 판(prev)의 태그를 그대로 물리면 대기가
    사슬 아래로 번져 이벤트 한 번에 뒷 판들이 동시에 깨어난다(독립 리뷰 실증).
    이 판 몫의 대기는 wait_push/wait_merge 인자만이 단다. size 를 안 주면
    부모 것을 승계한다(이슈 #703 크기 게이트, handle_handoff_api 의
    이어달리기와 같은 계약)."""
    tags = _strip_wait(parent_row["tags"])
    size = size or parent_row["size"] or "M"
    new_id = tracker.create(conn, title, body=(body or "").strip(),
                            tags=tags, size=size,
                            parent_id=parent_row["id"],
                            projects=_parent_pids(conn, parent_row["id"]),
                            # 출처(이슈 #619 A2) — 쪼개기도 계보라 `child` 다.
                            src=("child", f'#{parent_row["id"]} 쪼갬'))
    if new_id is None:
        return None
    _inherit_child(conn, parent_row["id"], new_id, wait_push=wait_push,
                   wait_merge=wait_merge)
    return new_id


def _merge_already_landed(conn, iid):
    """#iid 의 머지 요청이 **이미 성사됐고 대기 중인 것이 없으면** True —
    그때 `wait:merge` 를 달면 깨울 이벤트가 영영 안 온다(등록 순서: #256 은
    후속 등록 → merge-request 였지만 반대 순서도 정상이다). 요청이 하나도
    없으면 False(아직 등록 전 — 머지가 뒤따른다는 뜻)."""
    states = [r[0] for r in conn.execute(
        "SELECT state FROM merge_request WHERE issue_id=?", (iid,))]
    if not states:
        return False
    pending = [s for s in states if s in tracker.MERGE_OPEN_STATES]
    return "merged" in states and not pending


# 자기 머지 대기(이슈 #1779 D2-3)의 사건 이름 — 판 3 의 매일 점검이 이 글자로 센다. 대기는 `_handoff_wait_merge` 가,
# 깸은 착지 때 같은 이슈를 깨우는 머지 재개(Task 9)가 남긴다.
SELF_WAIT_EV, SELF_WOKEN_EV = "self_merge_wait", "self_merge_woken"
# 충돌 상대의 머지를 기다리기로 한 사건(이슈 #2360) — `merge-request --wait`(`merge_queue._blocked_by_prediction`)가 남기고
# detail 은 기다리는 머지 요청 번호다. 깸 사건은 없다 — 그 요청이 열려 있는 동안만 뜻이 있다(`awaited_open_request`).
CONFLICT_WAIT_EV = "conflict_merge_wait"


def _last_merge_wait(conn, iid: int):
    """이 이슈의 머지 대기 사건 가운데 가장 최근 것(`kind`·`detail`), 없으면 None. 태그 `wait:merge` 하나를 두 대기가 같이
    쓰므로 나중에 건 쪽이 지금 뜻이다. 순서는 행 번호로 잰다 — 시각은 초 단위라 같은 초의 대기·깸을 못 가른다."""
    return conn.execute(
        "SELECT kind, detail FROM session_event WHERE issue_id=? AND kind IN (?,?,?) ORDER BY id DESC LIMIT 1",
        (iid, SELF_WAIT_EV, SELF_WOKEN_EV, CONFLICT_WAIT_EV)).fetchone()


def self_merge_waiting(conn, iid: int) -> bool:
    """이슈가 **자기** 머지 착지를 기다리나(이슈 #1779 D2-3) — 태그 `wait:merge` 가 있고, 이 이슈의 머지 대기 사건
    가운데 가장 최근 것(`_last_merge_wait`)이 `self_merge_wait` 다.

    태그만으로는 못 가른다. `merge-request --wait` 가 같은 태그를 이슈 자신에 달아 「선행 이슈 M 의 머지를
    기다린다」를 뜻하고(사건은 `conflict_merge_wait`), 태그만 보면 M 을 기다리는 이슈가 자기 옛 머지 착지에 깬다."""
    row = tracker.get(conn, iid)
    if row is None or "wait:merge" not in (row["tags"] or "").split(","):
        return False
    last = _last_merge_wait(conn, iid)
    return last is not None and last["kind"] == SELF_WAIT_EV


def self_merge_landed(conn, iid: int) -> bool:
    """자기 머지 대기가 서 있는데 그 머지는 이미 들어왔나(이슈 #20018) — 발사 문에 막혀 `batch._resume_self` 가 되돌린 대기다.

    그 착지는 다시 오지 않는다. 「올 머지」로 읽으면 사람의 답이 영영 안 올 것을 기다리고, 나중에 건 예약을 다음 머지가 이긴다."""
    if not self_merge_waiting(conn, iid):
        return False
    rid = _last_merge_wait(conn, iid)["detail"] or ""
    req = tracker.merge_req(conn, int(rid)) if rid.isdigit() else None
    return req is not None and req["state"] == "merged"


def awaited_open_request(conn, iid: int) -> dict | None:
    """`merge-request --wait` 로 기다리는 머지 요청 행(이슈 #2360) — 아직 열려 있을 때만, 아니면 None.

    None 은 「거를 근거가 없다」다: 사건이 없거나(`--dep`+`wait:merge` 로 건 대기, 고치기 전의 `--wait`) 마지막 대기가 자기
    머지 대기이거나 그 요청이 끝났다(착지·실패·취소). 끝난 요청으로 거르면 실패 뒤 새 번호로 다시 올린 요청이나, 그 요청
    착지 때 못 깨운 대기자의 다음 착지를 놓쳐 영영 선다. 태그는 부르는 쪽이 본다."""
    last = _last_merge_wait(conn, iid)
    if last is None or last["kind"] != CONFLICT_WAIT_EV or not (last["detail"] or "").isdigit():
        return None
    req = tracker.merge_req(conn, int(last["detail"]))
    return req if req is not None and req["state"] in tracker.MERGE_OPEN_STATES else None


# `merge-request --wait` 가 **새로 만든** 확정 선행의 표지(이슈 #20271) — detail 은 JSON `{dep, rid, created}`(선행 이슈, 기다린
# 머지 요청, 그 선행 행의 created). 사람이 먼저 건 선행에 `--wait` 를 걸면 INSERT OR IGNORE 라 행이 그대로고 표지도 남기지
# 않는다. 표지가 없으면 대기가 풀린 뒤에도 선행이 남아, 여러 판짜리 상대를 기다린 이슈의 다음 `--wait` 를 `_other_open_deps` 가
# 「미완 선행」으로 거절했다(12-11 #20134 실측, 세션은 선행 해제 폼이 403 이라 `--anyway` 밖에 길이 없다).
CONFLICT_DEP_EV = "conflict_wait_dep"
WAIT_DEP_RELEASE_HEAD = "[머지 대기 선행 해제]"


def _dep_created(conn, iid: int, dep_id: int):
    r = conn.execute("SELECT created FROM issue_dep WHERE issue_id=? AND dep_id=? AND proposed=0",
                     (iid, dep_id)).fetchone()
    return r[0] if r is not None else None


def note_wait_dep(conn, iid: int, dep_id: int, rid: int) -> None:
    """`--wait` 가 방금 만든 선행에 표지를 단다 — 부르는 쪽이 「걸기 전에 없었다」를 확인한 뒤에만 부른다."""
    created = _dep_created(conn, iid, dep_id)
    if created is not None:
        tracker.add_event(conn, CONFLICT_DEP_EV, issue_id=iid,
                          detail=json.dumps({"dep": int(dep_id), "rid": int(rid), "created": created}))


def wait_deps(conn, iid: int) -> list[tuple[int, int]]:
    """`--wait` 가 걸었고 지금도 그대로인 선행 — `[(선행 이슈, 기다린 머지 요청 번호)]`, 번호를 모르면 0. 선행마다 가장 최근 표지만 본다.
    행이 없거나 created 가 표지와 다르면(사람이 지웠다 다시 걸었다) 사람 것이라 뺀다."""
    marks = {}
    for r in conn.execute("SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id",
                          (iid, CONFLICT_DEP_EV)):
        try:
            m = json.loads(r[0])
            marks[int(m["dep"])] = (int(m.get("rid") or 0), m.get("created"))
        except (ValueError, KeyError, TypeError):
            continue
    return [(d, rid) for d, (rid, created) in sorted(marks.items()) if _dep_created(conn, iid, d) == created]


def release_wait_deps(conn, iid: int, *, dep: int | None = None, finished_only: bool = False, why: str = "") -> list[int]:
    """표지가 가리키는 `--wait` 선행을 지운다 — 지운 선행 번호 목록(이슈 #20271).

    사람이 건 선행은 두고(`wait_deps`), `dep` 를 주면 그 선행만, `finished_only` 면 기다린 요청이 끝난(착지·실패·취소, 행 없음 포함) 것만 지운다 — 열린 요청을
    기다리는 선행은 살아 있는 대기다. 지울 때마다 그 이슈 로그에 한 줄을 남긴다."""
    out = []
    for d, rid in wait_deps(conn, iid):
        if dep is not None and d != int(dep):
            continue
        req = tracker.merge_req(conn, rid)
        if finished_only and req is not None and req["state"] in tracker.MERGE_OPEN_STATES:
            continue
        tracker.remove_dep(conn, iid, d)
        reason = why or "기다린 큐 {} {}".format(rid or None, req["state"] if req is not None else "없음")
        tracker.add_log(conn, iid, f"{WAIT_DEP_RELEASE_HEAD} #{d} — merge-request --wait 가 건 선행을 지웠다({reason})")
        out.append(d)
    return out


def _landed_merge_wait_note(conn, iid, bin_):
    """`wait:merge` 를 문 이슈가 기다릴 머지가 모두 이미 착지했으면 안내 한 줄을, 아니면 ''(이슈 #1795).

    판 밖 발견의 「등록하고 이 판 머지 뒤 바로 띄운다」는 `issue-new --dep <판> --tags wait:merge` 다. 등록과 선행 반영이
    HTTP 두 번이고 머지 큐는 등록 직후 머지하므로, 선행을 거는 순간 그 판의 머지가 이미 착지해 있을 수 있다 — 다시 올
    머지가 없으면 그 이슈는 「머지 대기」로 보이며 영영 안 뜬다. 기다리는 쪽은 머지 워커(`batch.merge_waiters`)와 같다 —
    부모와 확정 선행. 그중 하나라도 아직 머지 전(요청 없음 포함)이면 그 머지가 깨우므로 말없이 둔다.

    태그는 떼지 않고 사실과 띄우는 길만 알린다. 선행으로 거는 판은 늘 열려 있고(닫힌 이슈를 선행으로 걸면 이 API 가
    400 으로 거절한다), 열린 판은 1차 머지 뒤 2차 작업을 하며 다시 머지할 수 있다 — 착지만 보고 떼면 그 판 작업
    도중에 후속을 띄우게 된다(재리뷰 N1, 머지가 있었던 이슈 1156건 중 145건이 두 번 이상 머지했다). 더 머지할지는
    그 판의 세션이 알고, 이 줄은 `issue-new` 가 그 세션에게 찍는다."""
    row = tracker.get(conn, iid)
    tags = [t for t in (row["tags"] or "").split(",") if t] if row else []
    if "wait:merge" not in tags:
        return ""
    waits = [d for (d,) in conn.execute(
        "SELECT dep_id FROM issue_dep WHERE issue_id=? AND proposed=0", (iid,))]
    if row["parent_id"]:
        waits.append(row["parent_id"])
    if not waits or not all(_merge_already_landed(conn, w) for w in waits):
        return ""
    landed = " ".join(f"#{w}" for w in waits)
    rest = ",".join(t for t in tags if t != "wait:merge")
    return (f"{landed} 의 머지가 이미 착지했다 — 다시 머지하면 그때 #{iid} 를 깨우므로 wait:merge 는 그대로 둔다. "
            f"더 머지하지 않는다면 태그를 빼고 띄워라: {bin_}/issue set {iid} --tags '{rest}' 뒤 "
            f"{bin_}/issue-launch {iid}")


# 이어달리기 잔여 본문의 로그 상한(이슈 #487, 독립 리뷰 I4). 실측 근거:
# `_logs_block` 은 최근 PROMPT_LOG_MAX(10)행만 싣고 **행 길이는 안 자른다**
# (5,000자 행이 5,000자 그대로 실렸다). 그래서 이 상한의 몫은 "다음 회차에
# 닿게" 가 아니라 "한 회차 인계문이 프롬프트를 삼키지 않게" 다 — 닿는 것은
# 행 수 창이 보장한다(이어붙이기는 회차마다 2행이라 창 10행 = 최근 5회차,
# 바로 다음 회차는 항상 이번 쌍을 본다).
#
# 값은 인계문꼴 문서 243건 실측에서 왔다(재리뷰 NEW-5c). HANDOFF.md 204건 +
# specs 39건 `wc -m` 분포: 중앙값 6,814자 · p75 12,202자 · 최대 25,994자.
# 앞선 6,000 은 표본 **1건**(이 워크트리 HANDOFF.md 5,939자)에 맞춘 값이라
# 여유가 61자였고, 중앙값 문서를 자르는 상한이었다(6,000 이하는 43%뿐).
# 8,000 은 중앙값을 1,186자 여유로 넘겨 57.6%를 통째로 싣고, 창 최악을
# 5행 × 8,000 = 40,000자로 묶는다 — 그 최악은 **다섯 회차가 연달아 상한을
# 넘겨야** 나오고, 같은 사슬을 중앙값 인계문으로 채워도 5 × 6,814 ≈ 34,000자라
# 최악과 현실이 한 뼘 차이다. p75(12,202)까지 올리면 최악이 61,000자로 뛰어
# 인계문이 프롬프트 본문을 밀어낸다. plans/*.md(중앙값 3.9만자, 최대 22만자)는
# 이 분포에서 뺐다 — 플랜은 경로로 가리키는 문서지 본문에 붙여 넘기는 글이 아니다.
#
# 자른 사실은 반드시 적는다 — 조용히 잘린 잔여 목록이 '기록됨'과 함께 남는
# 것이 ESQD-141 의 얼굴이다(console.py 의 짧은 읽기 400 과 같은 판단). 그리고
# 잘린 뒷부분엔 **복구 경로가 없다**: `add_log` 는 이미 자른 문자열을 저장하고
# `_handoff_continue` 는 body 를 다른 어디에도 안 넘긴다. 안내 문구가 "전문은
# 어딘가 있다" 로 읽히면 다음 회차가 없는 원본을 찾아 헤맨다.
#
# **기준은 바이트가 아니라 문자다 — 그대로 둔다**(이슈 #494 B4, 2026-09-10
# 라이브 실측). 한글 본문에서 8,000자는 UTF-8 로 약 24KB 라 "8000" 이라는
# 숫자만 보면 바이트로 착각하기 쉽다. 실측 3건: ① 13.9KB(4,711자) 본문은 **안
# 잘렸다** ② 잘림 고지를 보려면 8,511자가 필요했다 ③ 8,000자 본문 하나가 다음
# 회차 프롬프트 13,685자를 차지했다. 그래도 문자 기준을 지키는 이유는 위
# 분포가 `wc -m`(문자)로 재졌고, 이 상한이 막으려는 해(프롬프트 점유)도 바이트가
# 아니라 문자·토큰에 비례하기 때문이다 — 바이트로 바꾸면 상한이 한글 2,666자로
# 급락해 중앙값 인계문의 60%가 잘린다.
#
# ③ 이 드러낸 창 잠식은 **상한이 아니라 창에서** 고쳤다 — 값을 낮추면 이번
# 회차 인계문이 잘려 나르는 정보가 줄지만, 다음 회차가 정말 필요한 것은 이번
# 전문 하나뿐이다. `_logs_block` 이 옛 회차 `[잔여 본문]` 행만 접는다
# (OLD_CONTINUE_BODY_KEEP). 그래서 창 최악은 8,000 + 9 × (200 + 날짜
# 접두 13자 + 접음 고지 ~48자) ≈ 10,400자로 묶이고, 위 "5행 × 8,000 =
# 40,000자" 최악 계산은 더는 성립하지 않는다(현실 배치 실측 9,287자).
CONTINUE_BODY_MAX = 8000


def _log_continue_body(conn, iid, body):
    """이어달리기 잔여 본문을 로그 한 줄로 남긴다 — 비었으면 안 남긴다.

    이어붙이기엔 새 이슈 body 가 없어, `--body-file` 로 온 잔여 전문이 여기
    안 실리면 다음 회차 프롬프트에 아무것도 안 닿는다(종전 갈래는 후속 이슈
    본문으로 전문이 실렸다 — 그러니 안 실으면 이어달리기가 종전보다 인계
    정보를 **덜** 나른다). `_logs_block` 이 개행을 공백으로 접으므로 줄 구조는
    남지 않는다 — 나르는 것은 글이지 서식이 아니다."""
    text = (body or "").strip()
    if not text:
        return
    if len(text) > CONTINUE_BODY_MAX:
        import tooltoken   # 함수 안 — `session_prompt` 와 같은 까닭
        cut = len(text) - CONTINUE_BODY_MAX
        text = (f"{tooltoken.close_cut(text[:CONTINUE_BODY_MAX])} "
                f"…(잘림 {cut}자 — 뒷부분은 어디에도 저장되지 않았다, "
                f"이 줄에 남은 앞부분이 전부다)")
    tracker.add_log(conn, iid, f"{CONTINUE_BODY_TAG} {text}")


def _continue_round(conn, iid, bg, kind=None):
    """같은 이슈 다음 회차 발사의 관문과 발사 — 응답 한 줄(이슈 #487, `_handoff_continue` 에서 떼어 냈다).
    자기 머지 대기가 착지를 다시 잴 때(`_handoff_wait_merge`)도 잔여 로그를 두 번 남기지 않고 이 한 벌을 탄다.
    `kind` 는 회차 성격(이슈 #20336) — 보통은 이어 회차고, 머지가 이미 착지해 기다리지 않고 바로 뜨는 갈래는 재개
    회차다(기다렸으면 착지 깨우기 `batch._wake_same_issue` 가 재개로 띄웠을 회차 — 착지 속도에 따라 성격이 갈리지 않게).
    기본값 `None` 은 이어 회차다(상수가 이 함수보다 아래에 있어 기본 인자로 못 쓴다)."""
    last_launch = tracker.last_launch_session(conn, iid)
    sess = tracker.sessions_for(conn, iid)
    last = sess[0] if sess else {}
    row = tracker.get(conn, iid)
    how = {"why": "합격선 안 이어달리기", "by": "own", "caller": bg, "lease_kind": "continue"}
    # 문(`launchgate`)이 맨 앞이다 — 보류나 보관 위로 띄우면 화면은 멈췄다고 하는데 세션은 돈다(`_mark_doing(auto=True)` 는
    # 보류를 안 덮는다). 회차 백스톱보다 앞인 것은 막힌 이슈에 백스톱 로그·알림(`backstop_skip`)을 남기지 않으려는 것이다.
    if held := launchgate.block(conn, row, by="own"):
        if launchgate.is_told(held):
            tell_pin(conn, iid, held)
        line = f"미발사 — {held}" + (_park_pc(conn, iid, held, last_launch or last, **how) or ("" if launchgate.is_far(held) else "(발사는 관제소에서)"))
    elif (rounds := rounds_since_landing(conn, iid)) >= MAX_AUTO_CHAIN:
        # 회차는 마지막 머지 착지 뒤만 센다(이슈 #1779 D5, `rounds_since_landing`).
        line = backstop_skip(conn, iid, rounds)
    else:
        began = tracker._now()
        try:
            line = _auto_launch(conn, iid, last_launch or last,
                                why="합격선 안 이어달리기", by="own",
                                caller=bg, lease_kind="continue", kind=kind or ROUND_NEXT)
            line += _park_pc(conn, iid, _held_in(conn, iid, line), last_launch or last, kind=kind or ROUND_NEXT, at=began, **how)
        except sqlite3.Error as e:
            line = (f"launch-failed: DB 조회 실패({e}) — 잔여는 기록됐다, "
                    "발사는 관제소에서")
    return line


def _reopen_closed_for_round(conn, iid, title, state="open") -> str:
    """닫힌(`done`) 이슈에 다음 회차를 이어붙이면 그 이슈를 다시 연다(이슈 #1863) — 응답에 실을 한 줄, 안 열었으면 ''.

    닫은 뒤 사람이 같은 세션에 새 지시를 주면 세션은 닫힌 합격선 이슈에 `issue-followup` 을 친다. 닫힌 채 두면
    `tracker.add_issue_tag` 가 `wait:merge` 를 안 붙이고, 착지 깨우기(`batch._resume_self`)·push 재개
    (`batch.push_waiters`)도 닫힌 이슈를 건너뛰어, 응답은 「띄운다」고 찍는데 아무것도 안 뜬다(#1833). 열기는
    `tracker.update` 라 reopen 사건이 남는다. 이어붙이기 갈래의 거절(409)을 다 지난 뒤에 부른다 — 거절한 호출이
    이슈를 열어 두면 안 된다. 날짜를 기다리는 인계는 `state="doing"` 으로 연다 — 열림이면 승인 대기열이 집을 일감으로 선다."""
    row = tracker.get(conn, iid)
    if row is None or row["state"] != "done":
        return ""
    tracker.update(conn, iid, state=state)
    tracker.add_log(conn, iid, f"[다시 열기] 닫힌 이슈에 다음 회차를 이어붙였다 — {title}")
    return "다시 열었다 — 닫힌 이슈에 다음 회차를 이어붙였다"


def _wait_merge_refusal(conn, row) -> str:
    """같은 이슈 `--wait-merge` 를 받지 않는 갈래(이슈 #1863) — 거절 글, 받으면 ''. 착지 깨우기와 같은 문(`launchgate`, 자기
    머지 대기는 `own`)이 막는 이슈다. 받아 두면 「띄운다」고 찍고 안 띄운다. 띄우지 말라고 넘긴 표식은 묻지 않는다 — 이 명령이
    그 표식을 떼거나(`--no-launch` 면) 일부러 단다."""
    tags = ",".join(t for t in (row["tags"] or "").split(",") if t != tracker.NO_LAUNCH_TAG)
    why = launchgate.block(conn, {**row, "tags": tags}, by="own", skip=("room",))        # 자리는 착지한 때 다시 본다
    if not why:
        return ""
    return (f"--wait-merge 거절 — {why}. 착지해도 다음 회차를 띄우지 않으니 기다림을 걸지 않았다"
            "(막은 것을 푼 뒤 다시 쳐라) — 아무것도 남기지 않았다")


def _handoff_continue(conn, iid, title, body, launch, do_push, bg, preset=None, kind=None):
    """합격선 안 잔여 — 새 이슈 없이 이 이슈에 세션을 이어붙인다(이슈 #487).

    잔여를 본문이 아니라 로그로 쌓는 이유: 이어붙이기는 한 이슈에 회차가
    쌓이는 구조라 본문에 얹으면 회차마다 본문이 자라 합격선 구획이 묻힌다.
    로그는 시각이 함께 남아 회차 순서도 읽힌다. 제목만이 아니라 `--body-file`
    본문까지 남기는 이유는 `_log_continue_body` 참조(독립 리뷰 I4).

    자동 발사 게이트는 **둘**이다(`_continue_round`). 먼저 자동 발사 문(`launchgate`, `by="own"`) —
    사람 보류·보관·결정 차단 위로 다음 회차를 띄우지 않는다. 그다음이 폭주 백스톱이다(독립 리뷰 I3) —
    `_auto_launch` 의 사슬 길이로는 못 잰다. 이어붙이기는 같은 id 로 부르니
    사슬이 안 자란다(실측: 16회 연속 이어달리기에 사슬 길이 1, 발사 16회).
    이 갈래의 깊이는 사슬이 아니라 **회차 수**다 — 마지막 머지 착지 뒤의 회차만 센다(이슈 #1779 D5).
    발사분의 `auto_next` 는 **안 본다**(이슈 #1481, 사용자 지시 2026-11-04 「세션이 알아서 다음
    회차 띄우면 돼」). 종전에는 사람이 발사 시점에 끈 값을 따랐는데(독립 리뷰 I2), 기본값이
    꺼짐이라 직접 띄운 발사의 절반쯤이 꺼진 채였고, 그때 세션은 스스로 `issue-launch` 를 쳐도
    자기 자신 때문에 409 를 받아 사람에게 발사를 넘겼다. 띄우지 말아야 할 회차는 세션이
    `--no-launch` 로 말한다 — 그때 이 이슈에 `hold:no-launch` 를 달아 다른 자동 길도 막는다
    (`tracker.NO_LAUNCH_TAG`). 발사분이 하나도 없어도 띄운다 — 가드(`sessguard`)가 산 세션을 본다.

    발사 가드는 `sessguard` 다(이슈 #841): bg(현 세션)는 `_auto_launch(caller=)` 로
    가드에서 빠지고, 그 말고 산 세션이 있으면 접힌다. 발사에 성공하면 인계 잠금
    (`continue`)이 남아 옛 세대(현 세션)가 멎을 때까지 그 이슈의 다른 시작·깨움을
    막는다 — 현 세션은 이 호출 뒤 턴을 끝내고 쉬므로 정지는 잠금 정리가 맡는다.

    이 갈래는 이슈를 닫지 않는다 — 닫기는 합격선을 다 채웠을 때다.

    preset(이슈 #1400)은 이 이슈에 정할 발사 옵션(`launch_preset_fields` 의 칸)이다 — 어느 갈래보다 먼저
    저장해 아래 이어달리기 발사와 나중의 push 재개가 그 값을 쓴다."""
    out = [f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"]
    if reopened := _reopen_closed_for_round(conn, iid, title):
        out.append(reopened)
    if preset:
        tracker.update(conn, iid, **preset)
    tracker.add_log(conn, iid, f"[잔여] {title}")
    _log_continue_body(conn, iid, body)
    if launch == "0":
        # 띄우지 말라고 넘겼다 — 표식은 `wait:push` 갈래보다 앞이다(같이 줘도 push 재개가 띄우지 않는다).
        tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    else:
        # 같은 이슈의 세션이 이번엔 보통으로 넘겼다 — 새 의사가 자기 옛 `--no-launch` 표식을 이긴다(머지 전
        # 리뷰 I1). 안 떼면 결정 답을 대화로 받아 이어 간 세션의 다음 이어가기·push 재개가 조용히 안 뜬다.
        tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    if do_push:
        row = tracker.get(conn, iid)
        tags = tracker.norm_tags(
            ",".join([row["tags"], "wait:push"]) if row["tags"] else "wait:push")
        tracker.update(conn, iid, tags=tags)
        out.append("wait:push — 배치 push 감지 시 이 이슈에서 자동 재개한다, "
                   "지금은 발사하지 않는다" + _preset_note(tracker.get(conn, iid)))
        return 200, "\n".join(out)
    if launch == "0":
        out.append(f"미발사 — issue-close 를 부르지 말고 멈춰라(사용자 결정 대기, 표식 "
                   f"{tracker.NO_LAUNCH_TAG} — 사람이 띄우거나 결정 답 재개가 뜨면 떨어진다)")
        return 200, "\n".join(out)
    out.append(_continue_round(conn, iid, bg, kind))
    # 안 떴어도 이 줄은 남는다 — 이어붙이기엔 잔여를 옮겨 갈 새 번호가 없어,
    # 여기서 닫으면 미완 합격선이 통째로 닫힌 이슈에 묻힌다.
    out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
    return 200, "\n".join(out)


def _round_start(conn, iid, bg) -> str:
    """이번 회차의 시작 시각(이슈 #1779 D2-3 ③) — 부른 세션의 이 이슈 세션 행 `created`, 그 행이 없으면 이 이슈의 가장
    최근 세션 행, 세션 행이 하나도 없으면 ''(모든 요청이 이번 회차 것이다 — 종전과 같다)."""
    if bg:
        r = conn.execute("SELECT MAX(created) FROM issue_session WHERE issue_id=? AND bg_id=?", (iid, bg)).fetchone()
        if r is not None and r[0]:
            return r[0]
    r = conn.execute("SELECT MAX(created) FROM issue_session WHERE issue_id=?", (iid,)).fetchone()
    return (r[0] or "") if r is not None else ""


def _landed_this_round(req, since: str, rid: int = 0) -> bool:
    """`req` 가 이번 회차의 착지인가 — `merged` 이고, 기다리기로 한 그 요청(`rid`)이거나 회차 시작(`since`) 뒤(같은 초
    포함)에 올라온 요청이다. 앞 회차가 올려 착지한 요청은 이번 회차가 기다릴 머지가 아니다(최종 리뷰 I1)."""
    if req is None or req["state"] != "merged":
        return False
    return bool(rid and req["id"] == rid) or (req["created"] or "") >= since


def _handoff_wait_merge(conn, iid, title, body, bg, preset=None, launch=""):
    """합격선·판 장부 이슈의 `--wait-merge` — 새 번호 없이 같은 이슈가 자기 머지 착지를 기다린다(이슈 #1779 D2-3).

    ① 이 이슈의 가장 최근 머지 요청이 없거나 `canceled` 면 409 이고 아무것도 남기지 않는다 — 깨울 머지가 없다.
    그 요청이 `merged` 인데 이번 회차 시작(`_round_start`) 앞에 올라온 것이어도 409 다 — 앞 판이 앞 회차에 착지했고
    이번 판은 아직 머지를 안 올렸다. 그 옛 착지를 세면 다음 회차가 바로 뜨고 인계 잠금 정리가 이 세션을 멈춰 이번 판
    일이 머지 전에 잘린다(최종 리뷰 I1). `_merge_already_landed` 도 같은 까닭으로 쓰지 않는다. ② 이번 회차의 요청이
    이미 `merged` 면 깨울 사건이 지나갔으니 `_handoff_continue` 로 바로 다음 회차를 띄운다(부른 세션은 `caller=bg` 로
    가드에서 빠진다).
    `[잔여]`·`[잔여 본문]` 로그는 `_handoff_continue` 가 한 번씩 남긴다 — 여기서 먼저 남기면 두 번이 된다.
    ③ 아니면(`waiting`·`approved`·`running`·`failed` — 실패는 수리 세션이 다시 올린다) 잔여를 로그로 남기고, 사건
    `self_merge_wait`(detail 은 요청 번호)와 이슈 자신의 `wait:merge` 를 그 순서로 남긴다. 그 사건이 `merge-request
    --wait` 의 같은 태그와 이 대기를 가른다(`self_merge_waiting`). 쓴 뒤 요청을 다시 재서 그새 이번 회차의 착지(같은 잣대
    `_landed_this_round` — 기다리기로 한 그 요청은 언제 올라왔든 센다)가 있으면 표식을
    조건부로 떼고(착지 깨우기와의 선점) 이긴 쪽만 `self_merge_woken` 을 남기고 다음 회차를 띄운다. 아니면 부른
    세션이 이 이슈에 묶인 세션일 때 정지를 예약한다(`issue-close` 와 같은 `dispatch.schedule_stop`).

    응답 첫 줄은 `_handoff_continue` 와 같은 `continue #<iid>` 다 — `bin/issue-followup` 이 이 줄을 보고
    owner·dep 를 건너뛴다(새 이슈가 없다). preset·`launch='0'` 은 `_handoff_continue` 와 같은 뜻이다 — 판에
    정한 발사 옵션은 착지 때 깨우는 발사가 쓰고, `--no-launch` 표식은 그 깨우기도 막는다."""
    refusal = _wait_merge_refusal(conn, tracker.get(conn, iid))
    if refusal:
        return 409, refusal
    reqs = tracker.merge_reqs_for(conn, iid)
    latest = reqs[-1] if reqs else None
    if latest is None or latest["state"] == "canceled":
        bin_ = cli_bin_for(auth.current())
        had = f"(마지막 요청 큐 {latest['id']} 는 취소됐다) " if latest else ""
        return 409, (f"머지 요청이 없다 — 먼저 {bin_}/merge-request {iid} <브랜치> --green \"…\" 로 판 머지를 "
                     f"올려라 {had}— 아무것도 남기지 않았다")
    since = _round_start(conn, iid, bg)
    if latest["state"] == "merged" and not _landed_this_round(latest, since):
        bin_ = cli_bin_for(auth.current())
        return 409, (f"이번 회차의 머지 요청이 없다 — 먼저 {bin_}/merge-request {iid} <브랜치> --green \"…\" 로 판 "
                     f"머지를 올려라 (마지막 요청 큐 {latest['id']} 는 이번 회차 전에 착지했다) — 아무것도 남기지 않았다")
    if latest["state"] == "merged":
        code, text = _handoff_continue(conn, iid, title, body, launch, False, bg, preset=preset, kind=ROUND_RESUME)
        launched = any(ln.startswith("launched") for ln in text.splitlines())
        note = ("머지가 이미 착지했다 — 다음 회차를 바로 띄웠다" if launched
                else "머지가 이미 착지했다 — 기다리지 않고 바로 다음 회차로 넘겼다(발사 여부는 위 줄)")
        return code, f"{text}\n{note}"
    rid = latest["id"]
    # 닫힌 이슈는 표식보다 먼저 연다(이슈 #1863) — 닫힌 채면 `add_issue_tag` 가 `wait:merge` 를 안 붙이고 착지 깨우기가
    # 건너뛴다.
    reopened = _reopen_closed_for_round(conn, iid, title)
    if preset:
        tracker.update(conn, iid, **preset)
    # 잔여 로그가 대기 표식보다 먼저다 — 표식이 서는 순간 착지 깨우기가 다음 회차를 띄울 수 있고, 그 회차의 발사문이
    # 이번 인계문을 읽어야 한다.
    tracker.add_log(conn, iid, f"[잔여] {title}")
    _log_continue_body(conn, iid, body)
    if launch == "0":
        tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    else:
        # 새 의사가 자기 옛 `--no-launch` 표식을 이긴다(`_handoff_continue` 와 같은 까닭) — 안 떼면 착지 깨우기가 안 뜬다.
        tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    # 사건이 표식보다 먼저다. 표식 없는 사건은 `self_merge_waiting` 이 태그를 먼저 보니 무해하지만, 사건 없는 표식은
    # 선행 대기(`merge-request --wait`)로 읽혀 자기 착지에 안 깬다.
    tracker.add_event(conn, SELF_WAIT_EV, issue_id=iid, bg_id=bg or "", detail=str(rid))
    tracker.add_issue_tag(conn, iid, "wait:merge")
    out = [f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"] + ([reopened] if reopened else [])
    # 쓴 뒤 다시 잰다 — 세션은 `merge-request` 직후 이 명령을 부르고 큐는 등록 직후 머지하므로, 위에서 읽은 뒤 표식을
    # 쓰기 전에 착지하면 깨울 사건이 이미 지나가 있다. 착지 깨우기도 같은 표식을 조건부로 떼므로(`claim_issue_tag`)
    # 떼는 데 성공한 한쪽만 띄운다.
    now = tracker.merge_reqs_for(conn, iid)
    if now and _landed_this_round(now[-1], since, rid):
        if tracker.claim_issue_tag(conn, iid, "wait:merge"):
            tracker.add_event(conn, SELF_WOKEN_EV, issue_id=iid)
            if launch == "0":
                out.append(f"머지(큐 {now[-1]['id']})가 방금 착지했다 — 표식 {tracker.NO_LAUNCH_TAG} 라 다음 회차는 "
                           "띄우지 않는다(사람이 띄운다)")
            else:
                line = _continue_round(conn, iid, bg, ROUND_RESUME)
                out.append(line)
                out.append("머지가 이미 착지했다 — 다음 회차를 바로 띄웠다" if line.startswith("launched")
                           else "머지가 이미 착지했다 — 기다리지 않고 바로 다음 회차로 넘겼다(발사 여부는 위 줄)")
            out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
            return 200, "\n".join(out)
        # 떼기에 졌다 — 착지 깨우기가 이미 이 표식을 집어 다음 회차를 맡았다. 띄우지도, 정지를 또 예약하지도 않는다.
        # 이 세션은 위 `self_merge_wait` 사건으로 넘긴 세션(`batch.handed_off_bgs`)이 됐다 — 착지 깨우기
        # (`batch._wake_same_issue`)가 다음 회차를 띄울 때 산 넘긴 세션이 하나면 그 정지를 건다.
        out.append(f"머지(큐 {rid})가 방금 착지해 착지 깨우기가 다음 회차를 맡았다 — 이 세션은 멈춰라"
                   "(정지 예약은 착지 깨우기 몫이라 이 응답은 걸지 않았다)")
        out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
        return 200, "\n".join(out)
    scheduled, stop_line = _stop_caller(conn, iid, bg)
    out.append(f"wait:merge — 머지(큐 {rid})가 착지하면 이 이슈 다음 회차를 띄운다."
               + (_STOPPING if scheduled else "") + _preset_note(tracker.get(conn, iid)))
    if launch == "0":
        out.append(f"미발사 표식 {tracker.NO_LAUNCH_TAG} — 착지해도 다음 회차를 띄우지 않는다(사람이 띄운다)")
    out.append(stop_line)
    out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
    return 200, "\n".join(out)


# 인계 응답 머리 줄의 정지 꼬리 — 이 응답이 정지를 실제로 예약했을 때(`stop-work:` 줄이 같이 나갈 때)만 붙인다(#1779 판 3).
_STOPPING = " 이 세션은 곧 정지한다"


def _stop_caller(conn, iid, bg) -> tuple[bool, str]:
    """기다림 인계(`--wait-merge`·`--wait-until`)가 부른 세션의 정지를 예약한다 — (예약했나, 응답 한 줄).

    부른 세션이 이 이슈에 묶인 세션일 때만 `dispatch.schedule_stop` 을 건다(`issue-close` 와 같은 규칙). 줄은
    `stop-work: #<일> <bg>`(예약함)·`stop-failed: …`·`부른 세션을 몰라 …` 가운데 하나다. 예약하지 않았으면 머리 줄이
    「곧 정지한다」를 말하면 안 된다 — 뒤 줄이 「스스로 멈춰라」라 두 줄이 어긋난다(2026-11-16 라이브)."""
    if bg and any(r["bg_id"] == bg for r in sessguard._bound(conn, iid)):
        try:
            return True, f"stop-work: #{dispatch.schedule_stop(conn, bg, issue_id=iid)} {bg}"
        except LookupError as e:
            return False, f"stop-failed: {bg} {e} — 스스로 멈춰라"
    return False, "부른 세션을 몰라 정지를 예약하지 않았다 — 스스로 멈춰라"


def _handoff_wait_until(conn, iid, title, body, bg, until: str, cond: str, pan: str, preset=None) -> tuple[int, str]:
    """`--wait-until <날짜> --cond "<조건>" [--pan <판>]` — 세션이 기다릴 수 없는 조건이 남은 판을 그
    날짜까지 기다림으로 둔다(이슈 #1779 D3). 그날 배치 잡 「판 깨우기」(`batch.wake_waiting_pans`)가 같은 이슈를 다시
    띄운다. 새 번호는 따지 않는다.

    판 장부가 없으면 이슈 행에 적는다(`resvact.put`, 이슈 #20018) — `pan` 을 주면 400, 팀 이슈는 그 칸이 이 PC 에만 남아 409 다. 팀으로
    올라갈 차례인 이슈도 409 다. 나머지(잔여 로그, 닫힌 이슈 다시 열기, 정지 예약)는 장부 쪽과 같다.

    검사는 쓰기 앞에서 다 한다 — `until` 이 비면 오늘 + `hold_review.REVIEW_DAYS`(날짜로 말할 수
    없는 조건도 다시 잴 날이 있어야 한다), 꼴이 아니거나 지난 날짜면 400, `cond` 가 비면 400, 판은 `pan` 이거나 지금
    진행 판이고 둘 다 없으면 409. 조건 글 끝의 깨울 대상 표지(`condwake`, 이슈 #20348)도 여기서 거른다 — 없는 이슈·요청·판,
    자기 이슈를 판 없이 건 것, 이미 실패한 요청은 400, 대상이 이미 모두 끝났으면 409 이고 표지 없이 `#숫자` 가 든 조건은 응답에 안내 한 줄을
    더한다(거절하지 않는다). 상태 줄 쓰기와 `[판 장부]` 로그는 `issue-pan` 과 같은 `pan_ledger.apply` 다(문법·
    판 있음 검사도 거기서 한다 — 조건 글이 한 줄이 아니면 400). 그 판을 그 날짜에 이미 깨웠으면(`pan_ledger.pan_woken`)
    400 이다 — 깨운 (판, 날짜)는 다시 깨우지 않으니 받으면 영영 안 깬다.

    그 뒤 닫힌 이슈면 진행으로 다시 열고(닫힌 채면 깨우기가 안 본다) 옛 `hold:no-launch` 표식을 떼고 `[잔여] {title}`·
    `[잔여 본문]` 을 남긴다. 남은 판(`unfinished`)이 모두 기다림이면 사건 `resv_on`(detail `<판>:<날짜>`)을 남기고 부른 세션의
    정지를 예약한다(`_handoff_wait_merge` 와 같은 규칙). 이슈 상태는 쓰지 않는다 — 보류는 사람만 세운다(이슈 #20018). 이미
    사람이 보류한 이슈면 그 사실을 응답에 싣는다. 할 수 있는 판이 남았으면 정지를 예약하지 않는다 — 그 세션이 다음 판을 잇는다. 응답 첫 줄은
    `continue #<iid>` 다(`bin/issue-followup` 이 owner·dep 를 건너뛴다)."""
    import hold_review     # 지연 import — hold_review 는 issues 를 함수 안에서만 부른다(순환 없음)
    row = tracker.get(conn, iid)
    pans = pan_ledger.parse_ledger(row["body"] or "")
    pan = (pan or "").strip()
    if not pans and pan:
        return 400, "판 장부가 없다 — --pan 을 빼고 다시 쳐라(이슈 전체가 그날 다시 뜬다). 아무것도 남기지 않았다"
    import defaults        # 지연 import — 설정 「예약 시각 기본값」(이슈 #20485 3-2)
    today = tracker.today_str()
    hm_default = defaults.get(conn, "resv.default_time")
    raw = (until or "").strip()
    if not raw:
        day, hm = (_dt.date.fromisoformat(today) + _dt.timedelta(days=hold_review.REVIEW_DAYS)).isoformat(), hm_default
    else:
        got = resvtime.parse_when(raw, hm_default)
        if got is None:
            return 400, f"--wait-until 때 꼴이 아니다: {raw!r} — YYYY-MM-DD 나 YYYY-MM-DDTHH:MM 로 준다. 아무것도 남기지 않았다"
        day, hm = got
    if day < today:
        return 400, f"--wait-until 날짜 {day} 가 오늘({today})보다 앞이다 — 아무것도 남기지 않았다"
    if resvtime.stamp(day, hm) <= tracker._now()[:16]:
        return 400, (f"--wait-until 때 {day} {hm} 이 지났다 — 시각을 붙여 준다(예 --wait-until {day}T23:00). "
                     "아무것도 남기지 않았다")
    when = resvtime.ledger_when(day, hm)
    cond = (cond or "").strip()
    if not cond:
        return 400, "--cond 가 비었다 — 무엇을 기다리는지(다시 잴 조건)를 적는다. 아무것도 남기지 않았다"
    code, text = condwake.check_new(conn, iid, cond)          # 깨울 대상 표지(이슈 #20348) — 쓰기 앞에서 거절한다
    if code != 200:
        return code, text
    if not pans:
        k = 0
    elif pan:
        if not pan.isdecimal():
            return 400, f"--pan 은 판 번호다: {pan!r} — 아무것도 남기지 않았다"
        k = int(pan)
    else:
        doing = next((p for p in pans if p.state == "진행"), None)
        if doing is None:
            return 409, "진행 판이 없다 — --pan 으로 기다릴 판을 정하라. 아무것도 남기지 않았다"
        k = doing.k
    if pans and pan_ledger.pan_woken(conn, iid, k, when):
        # 깨운 (판, 때)는 다시 깨우지 않는다 — 받으면 그 기다림은 영영 안 깬다(보류 재고도 기다림 판은 안 묻는다).
        # `apply` 도 거절하지만 글자까지 같은 값은 무동작으로 받으므로, 그대로 다시 기다리는 세션을 여기서 막는다.
        return 400, f"{pan_ledger.woken_refusal(k, when)}. 아무것도 남기지 않았다"
    code, text = (pan_ledger.apply(conn, iid, k, f"기다림 {when} — {cond}") if pans
                  else resvact.put(conn, iid, day, cond, hm=hm, bg=bg or ""))
    if code != 200:
        return code, _handoff_resv_refusal(conn, iid, text)
    reopened = _reopen_closed_for_round(conn, iid, title, state="doing")
    if preset:
        tracker.update(conn, iid, **preset)
    # 새 의사가 자기 옛 `--no-launch` 표식을 이긴다(`_handoff_continue` 와 같은 까닭) — 안 떼면 그날 발사가 거절된다(#2118).
    tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    tracker.add_log(conn, iid, f"[잔여] {title}")
    _log_continue_body(conn, iid, body)
    out = [f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}"]
    hint = condwake.hint(cond)         # 표지 없이 조건 글에 `#숫자` 가 들면 안내 한 줄(거절하지 않는다)
    row = tracker.get(conn, iid)
    rest = pan_ledger.unfinished(pan_ledger.parse_ledger(row["body"] or "") or [])
    nxt = next((p for p in rest if p.state != "기다림"), None)
    if nxt is not None:
        out.append(f"판 {k} 기다림 — 이어서 판 {nxt.k} 를 하라")
        out += [reopened] if reopened else []
        out += [hint] if hint else []
        out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
        return 200, "\n".join(out)
    if pans:                           # 장부 없는 예약의 사건은 `resvact.put` 이 예약과 함께 남겼다
        tracker.add_event(conn, pan_ledger.RESV_ON_EV, issue_id=iid, bg_id=bg or "", detail=f"{k}:{resvtime.stamp(day, hm)}")
    scheduled, stop_line = _stop_caller(conn, iid, bg)
    out.append(f"예약 — {f'판 {k} 를 ' if pans else ''}{when} 에 다시 띄운다." + (_STOPPING if scheduled else "") + _preset_note(row))
    if row["state"] == "hold" and not pan_ledger.wait_hold_is_ours(conn, iid):
        out.append("사람이 보류했다 — 풀어야 그날 뜬다")
    out += [reopened] if reopened else []
    out.append(stop_line)
    out += [hint] if hint else []
    out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
    return 200, "\n".join(out)


def _handoff_resv_refusal(conn, iid, text):
    """`resvact.put`·`put_room` 의 거절 글에 다음 할 일을 붙인다 — 팀 이슈의 장부 없음·올리는 중(`_handoff_wait_until`·`_handoff_wait_room`)."""
    if text == resvact.TEAM_NO_PAN:
        text += f"\n판 장부를 먼저 등록하라: {cli_bin_for(auth.current())}/issue-milestone {iid} --file <장부.md>"
    elif text in (resvact.TEAM_RISING, resvact.TEAM_STUCK):
        # 사람 확인 없는 줄은 산 세션이 묶이면 안 올라가고, 확인한 줄(`confirmed`)은 서버에 닿을 때를 기다린다(`teampromote._ready`)
        confirmed = conn.execute("SELECT confirmed FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
        waits = "팀 서버에 닿으면 올라간다" if confirmed and confirmed[0] else "이 세션이 끝나야 올라간다"
        text += (f"\n{waits} — 기다리지 말고 다시 잴 날짜와 조건을 남기고 멈춰라: "
                 f"{cli_bin_for(auth.current())}/issue-log {iid} \"<날짜와 조건>\"")
    return f"{text}\n— 아무것도 남기지 않았다"


def _handoff_wait_room(conn, iid, title, body, bg, cond: str, pan: str, preset=None) -> tuple[int, str]:
    """`--wait-room [--cond "<먼저 잴 것>"] [--pan <판>]`(이슈 #20485 3-2) — 계정 여유가 돌아오면 같은 이슈를 다시 띄운다. 새 번호는
    따지 않는다. 저장은 `resvact.put_room`(꼬리표 `wait:acct` + 맡김 사건 `wake.room`)이고, 다시 띄우는 것은 `batch.resume_on_acct` 다.
    장부 판은 건드리지 않는다 — `--pan` 은 깨움에 싣는 판 번호뿐이다(설계 6절). 깨울 대상 표지는 정한 때와만 쓴다(400).
    나머지(닫힌 이슈 다시 열기, 정지 예약, 잔여 로그)는 `_handoff_wait_until` 과 같은 차례다. 응답 첫 줄은 `continue #<iid>` 다."""
    row = tracker.get(conn, iid)
    pans = pan_ledger.parse_ledger(row["body"] or "")
    pan, cond = (pan or "").strip(), (cond or "").strip()
    if condwake.mark_body(cond):
        return 400, "--wait-room 에는 깨울 대상을 달지 않는다 — 「더 일찍」은 정한 때(--wait-until)와만 쓴다. 아무것도 남기지 않았다"
    if not pans and pan:
        return 400, "판 장부가 없다 — --pan 을 빼고 다시 쳐라(이슈 전체가 다시 뜬다). 아무것도 남기지 않았다"
    if pan and not pan.isdecimal():
        return 400, f"--pan 은 판 번호다: {pan!r} — 아무것도 남기지 않았다"
    k = int(pan) if pan else 0
    code, text = resvact.put_room(conn, iid, cond, k=k, bg=bg or "")
    if code != 200:
        return code, _handoff_resv_refusal(conn, iid, text)
    said_tail = text.split(". ", 1)[1] if ". " in text else ""
    reopened = _reopen_closed_for_round(conn, iid, title, state="doing")
    if preset:
        tracker.update(conn, iid, **preset)
    tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
    tracker.add_log(conn, iid, f"[잔여] {title}")
    _log_continue_body(conn, iid, body)
    row = tracker.get(conn, iid)
    scheduled, stop_line = _stop_caller(conn, iid, bg)
    out = [f"continue #{iid} — {OPS_SVC_BASE}/issues/{iid}",
           f"예약 — {f'판 {k} 를 ' if k else ''}계정 여유가 돌아오면 다시 띄운다." + (_STOPPING if scheduled else "") + _preset_note(row)]
    out += [said_tail] if said_tail else []
    if row["state"] == "hold" and not pan_ledger.wait_hold_is_ours(conn, iid):
        out.append("사람이 보류했다 — 풀어야 뜬다")
    out += [reopened] if reopened else []
    out.append(stop_line)
    out.append("이 이슈는 닫지 마라 — 합격선을 다 채웠을 때 닫는다")
    return 200, "\n".join(out)


def handle_handoff_api(iid, title, body, launch="", wait_push="",
                       wait_merge="", outside="", bg="", size="",
                       body_default="", model="", effort="", replace="",
                       wait_until="", cond="", pan="", wait_room="", told_pc=""):
    """POST /issues/<id>/handoff — 발사 세션이 잔여 작업을 후속 이슈로 넘기는
    평문 경로(CLI `bin/issue-followup`, 이슈 #30 추가요건). close API 와 같은
    계약(헤더 토큰·평문 응답)이고, 본문(raw)은 후속 이슈의 body 가 된다.

    응답 첫 줄은 고정형 `followup #<id> — <url>`. 자동 이어발사가 되면
    `launched · <id8>` 줄이, 시도했지만 실패하면 `launch-failed: …` 줄이
    따른다 — 등록 성공과 발사 실패는 별개 사실이라 200 에 함께 싣는다(발사
    실패로 40x 를 내면 호출자는 등록까지 안 된 줄 알고 재등록한다).

    후속은 **곧바로 발사한다** — 부모 발사분의 `issue_session.auto_next` 는 안 본다(이슈
    #1481, 사용자 지시 2026-11-04). 발사 옵션(ctx_max·model·effort·skip_perms·notify)은
    여전히 부모의 가장 최근 발사분에서 승계한다. launch='0' 은 강제 끔(세션이 사용자
    결정 대기 등으로 이어가면 안 될 때)이고, 그 후속(이어붙이기면 이 이슈)에
    `hold:no-launch` 를 달아 닫기 뒤 다음 판·push·머지 재개·대기열도 띄우지 않게 한다
    (`tracker.NO_LAUNCH_TAG` — 사람이 손으로 띄우면 떨어진다). 원 이슈는
    닫지 않는다 — 그건 뒤따르는 issue-close 의 몫이다(각자 한 가지 일).

    wait_push='1'(이슈 #107 7항)이면 후속에 `wait:push` 태그를 얹고 지금은
    발사하지 않는다 — origin/develop push 가 감지될 때 batch tick 이 자동
    재개한다(#43 리드타임 55h 의 원인이 push 대기였다). 표식은 세션이 등록
    시점에 붙인다 — 사람이 손으로 관리하는 태그가 아니다.

    wait_merge='1'(이슈 #262)은 다른 축이다 — 후속이 **이 이슈 브랜치의 로컬
    머지만** 전제하면(코드 후속 등) 여기다. `wait:merge` 를 얹고 머지 워커가
    성공 갈래에서 재개한다(batch.resume_on_merge). push 대기로 걸면 배치
    (평일 09:00)까지 놀린다(#261 실측). 단 **이미 머지됐고 대기 중 요청이
    없으면 태그를 달지 않는다** — 깨울 이벤트가 안 오는 태그는 영구 대기다;
    그때는 보통 갈래(즉시 발사)로 흐르고 응답에 그 사실을 적는다.
    둘 다 '1' 이면 push 가 이긴다(더 늦은 이벤트). 합격선 구획이나 판 장부가 있는 이슈(`same_issue_track`)는
    자식을 만들지 않고 같은 이슈가 자기 머지를 기다린다(이슈 #1779 D2-3, `_handoff_wait_merge`).

    outside(이슈 #487): 잔여가 **이번 판 합격선 밖**이라는 세션의 판단과 그
    근거다. 이슈 본문에 합격선 구획(또는 판 장부, 이슈 #1779)이 있고 이 값이 비어 있으면 새 번호를
    따지 않고 같은 이슈에 세션을 이어붙인다 — 기본값이 이어붙이기다. 판단은
    세션이 하지만 통과 편향이 있어, 틀렸을 때 싼 쪽을 기본으로 뒀다(새 이슈를
    잘못 고르면 번호가 영구히 흩어진다). 합격선 구획이 없으면 이 인자와
    무관하게 종전 동작이다. 이어붙이기엔 새 이슈 body 가 없으므로 raw 본문은
    후속 이슈 본문 대신 `[잔여 본문]` 로그로 남는다(_log_continue_body) —
    다음 회차 프롬프트가 그 로그로 인계문을 받는다. bg 는 현 세션 id8 — 이어달리기가 자기 가드에
    안 막히게 `_auto_launch(caller=, lease_kind="continue")` 로 넘어가고, 발사에 성공하면
    인계 잠금이 남는다(이슈 #841).

    **조각(부모가 조정 이슈 — `coord.parent_coord`)은 이 API 를 어느 갈래로도 못 쓴다**(이슈 #841·#883) —
    새 번호(`--wait-merge`·`--outside`·`--replace`·합격선 구획 없음)도, 같은 이슈에 잇기(`--wait-push`·`--no-launch`
    포함)도 409 로 거절하고 아무것도 만들거나 남기지 않는다. 조각은 닫고 남은 일은 조정 이슈 로그의
    `[조각 #N 발견]` 줄로 넘긴다(조정자가 새 조각으로 띄운다). 거절은 조정자 칸 409 와 404 뒤, `do_push`·
    `do_merge` 계산과 이어가기 갈래 앞이다. 문구는 조각 발사문 꼬리와 같은 말이라 한 곳
    (`_frag_no_continue`)에서 짓고, 300자 안이어야 한다 — `bin/issue-followup` 이 거기서 자른다. 조각의
    자식(조정 이슈의 손자)은 조각이 아니라 종전대로다. 갈래를 가리지 않는 것이 규칙이다 — 어느 갈래도 되살리지
    말고 한 갈래만 여는 식으로 좁히지도 마라. 사례(#863): 발사가 꺼진 조각이 머지 뒤 이어가자 이슈가 doing 으로
    남은 채 세션만 멈춰 조정자에게 닫힘·발견이 안 갔고 `coord-launch` 의 의존 판정이 뒤 조각을 9시간 막았다.

    **현재 조정자(`bg` 가 조정자 칸의 세션)는 이 API 로 넘기지 못한다**(이슈 #841 spec 9.4) — 어느
    갈래든 409 「조정자는 coord-handover 로 넘긴다」이고 아무것도 만들거나 남기지 않는다(handoff-relay
    permit 거절과 짝). 합격선 안 이어가기가 조정 갈래로 들어가면 caller·잠금을 버려 조정자가 자기에게
    글을 넣는다.

    **조수 이슈(이슈 #20111)도 어느 갈래로든 409 다** — 이 길은 원장을 안 거치고 다음 회차나 자식을 띄운다. 조수의 세대는
    `handoff-relay --ledger`, 다른 일은 `issue-new` 다. 사람의 화면 후속(`handle_followup`)은 그대로 된다. 임시 조수 이슈(판 3)도
    409 다 — 부탁 하나를 끝내면 닫는 이슈라 잇지 않는다.

    body_default(재리뷰 NEW-3): **새 번호를 딸 때만** 쓰는 빈 본문 대체값이다.
    빈 본문으로 새 이슈를 만들면 후속에 아무 글이 없어 호출자가 기본 문구를
    넣는데(verdict 의 "판정: 다시" — 그 호출자는 지금 사람이 못 타는 경로다,
    이슈 #494 B5), 그 값을 호출자가 body 로 미리 넣어 버리면
    이어붙이기 갈래에서 내용 없는 `[잔여 본문]` 행이 창을 먹는다(회차 5번이면
    10행 창이 통째로 상투구다). 그래서 대체는 여기 — 새 이슈 본문을 짓는
    자리 — 에서만 한다. CLI 는 이 인자를 안 넘기므로 종전대로 빈 본문이다.

    size(이슈 #703 크기 게이트, brief 표 밖 — `bin/issue-followup --size` 가
    실어 보내도 이 시그니처에 자리가 없어 서버가 버리던 자리였다)는 **새
    번호를 딸 때만** 쓴다 — 이어붙이기(`_handoff_continue`)는 새 행을 안
    만드니 볼 일이 없다. 값을 안 주면(빈 문자열) 부모 크기를 승계한다
    (`_spawn_child` 와 같은 계약) — 이 후속이 부모와 다른 크기일 이유가
    없는 게 기본값이고, 사람이 명시하면 그 값이 이긴다.

    replace(이슈 #1799, `bin/issue-followup --replace "<사유>"`)는 **이 이슈를 새 번호로 갈아탄다**는 뜻이다 — 재해석
    재등록(`reinterpret_prompt`)이 쓴다. 합격선 구획이 있어도 이어붙이지 않고 새 번호를 따는 것은 `outside` 와 같지만,
    대체 이슈는 원 이슈의 합격선 그 자체라 판 밖 후속 표식을 달지 않는다 — 원 이슈의 다음 판이고, 원 이슈를 닫을 때
    미응답 결정이 그리로 이월된다. `outside` 와 함께 주면 아무것도 만들기 전에 400 이다(둘은 정반대 판단이다).
    판이 남은 판 장부 이슈(`pan_ledger.unfinished` 가 비지 않음)에서는 새 분할이라(이슈 #1779 D10) 아무것도 남기기 전에
    409 다 — 거절 글은 `split_refusal` 의 장부 안내와 「남은 판을 끝남·안 함으로 적은 뒤 다시」다.

    **API 구동기의 상자**(`driver.pins`, 이슈 #20643)가 새 번호를 따면 등록만 한다 — 태그, 하루 상한, 기록은 `disposition.box_*` 이고 사람이
    띄워야 뜬다. 같은 이슈에 잇는 것은 지금대로 API 세션으로 뜬다.

    model·effort(이슈 #1400, `bin/issue-followup --model --effort`)는 **판에 정할 발사 옵션**이다 — 새 번호면
    그 새 이슈에, 합격선 안 이어붙이기면 같은 이슈에 저장한다. 저장은 `_auto_launch` 호출보다 **먼저**다 —
    바로 이어 뜨는 발사가 그 값을 써야 한다. `-` 는 지우기, 빈 값은 안 건드림이다. 목록 밖이면 아무것도 만들거나
    남기기 전에 400 이다.

    wait_until·cond·pan(이슈 #1779 D3, `bin/issue-followup --wait-until [<날짜>] --cond "<조건>" --pan <판>`)은 **판이나
    장부 없는 이슈를 날짜까지 기다리게 한다**(`_handoff_wait_until`). wait_until 은 날짜이거나 값 없이 쓴 `1`(오늘 + 28일)이다.
    새 번호를 따지 않는다. 다른 넘김 축(`wait_push`·`wait_merge`·`outside`·`replace`·`launch='0'`)과
    같이 주거나 wait_until 없이 cond·pan 만 주면 아무것도 남기기 전에 400 이다. wait_until 은 시각을 붙일 수 있다
    (`YYYY-MM-DDTHH:MM`, 이슈 #20485 3-2). wait_room='1'(`--wait-room`)은 때 대신 계정 여유가 돌아오면 띄운다(`_handoff_wait_room`) —
    wait_until 과 같이 못 쓰고 다른 넘김 축과의 규칙은 같다.

    어느 PC 에서 불렀는지 모르는 wait_merge 는 아무것도 남기기 전에 409 다(이슈 #20676) — 머지 요청도 거절되어 깨울 착지가 안 온다.
    가르는 것은 머지 요청과 같은 `merge_queue.caller_pc` 이고 `told_pc` 는 `config.PC_HEADER` 머리다."""
    bin_ = cli_bin_for(auth.current())
    title = (title or "").strip()
    if not title:
        return 400, "후속 제목이 비었다 — 아무것도 만들지 않았다"
    preset, bad = launch_preset_fields(model, effort)
    if bad:
        return 400, bad + " — 아무것도 만들지 않았다"
    if outside.strip() and replace.strip():
        return 400, ("--outside(합격선 밖 별건)와 --replace(이 이슈를 새 번호로 갈아탐)는 같이 못 쓴다 — "
                     "아무것도 만들지 않았다")
    wait_until, room = (wait_until or "").strip(), wait_room == "1"
    if room and wait_until:
        return 400, "--wait-room 과 --wait-until 은 같이 못 쓴다 — 아무것도 만들지 않았다"
    if not (wait_until or room) and ((cond or "").strip() or (pan or "").strip()):
        return 400, "--cond·--pan 은 --wait-until 이나 --wait-room 과 함께 쓴다 — 아무것도 만들지 않았다"
    if (wait_until or room) and (wait_push == "1" or wait_merge == "1" or outside.strip() or replace.strip() or launch == "0"):
        return 400, ("--wait-until(때 기다림)·--wait-room(계정 여유 기다림)은 --wait-push·--wait-merge·--outside·--replace·--no-launch 와 "
                     "같이 못 쓴다 — 아무것도 만들지 않았다")
    if wait_merge == "1":
        import merge_queue  # 함수 안 — merge_queue → batch → issues 순환
        if why := merge_queue.caller_pc(told_pc)[1]:
            return 409, why
    try:
        conn = tracker.connect()
        try:
            slot = tracker.coord_slot(conn)
            if bg and slot is not None and slot["bg_id"] == bg:
                # 현재 조정자의 인계는 세대 교체 한 길이다(이슈 #841 spec 9.4, relay permit 거절과 짝). 이 길로
                # 이어가면 조정 갈래(`_auto_launch` → `coord.call`)가 caller·잠금을 버려 조정자가 자기에게 글을
                # 넣는다. 갈래(이어붙이기·새 번호·대기 표식)를 가리기 전에, 아무것도 남기기 전에 거절한다.
                return 409, ("이슈 조정자는 coord-handover 로 넘긴다 — issue-followup 으로 잇지 않는다(원장이 "
                             f"인계문이다). 원장을 갱신하고 {bin_}/coord-handover 를 "
                             "불러라")
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            if secretary_ledger.is_secretary(row):
                return 409, (f"조수는 `handoff-relay --ledger {iid}` 로 넘긴다. 다른 일은 `{bin_}/issue-new` 로 띄운다. "
                             "아무것도 만들지 않았다")
            if secretary_ledger.is_temp(row):
                return 409, (f"{secretary_ledger.TEMP_NAME}는 후속으로 잇지 않는다 — 부탁을 마치면 `{bin_}/issue-close {iid}` 로 닫는다. 다른 일은 "
                             f"`{bin_}/issue-new` 로 띄운다. 아무것도 만들지 않았다")
            # 조각은 어느 갈래로도 못 잇는다(위 docstring) — 갈래를 가리기 전에, 아무것도 남기기 전에 거절한다.
            # 새 번호를 따는 갈래가 막히는 까닭은 그 자식(조정 이슈의 손자)이 조각이 아니라서 닫힘·머지·결정
            # 사건이 직접 부모만 보는 조정자 우편(`coord.record_event`)에 안 닿고, 발사문이 일반 꼬리를 받으며,
            # 부모 조각은 잔여가 안 보이는 채 닫혀 의존 조각이 일찍 풀리기 때문이다. 프롬프트만으로는 못 막는다
            # (공통 꼬리가 `--wait-merge` 를 권한다).
            cid = coord.parent_coord(conn, iid, row)
            if cid:
                return 409, _frag_no_continue(iid, cid)
            if disposition.is_held(row) and disposition.session_hand():
                # 「위임대기」 판(이슈 #1963) — 합격선이 있으면 이 이슈의 다음 회차가, 없으면 `위임대기` 를 물려받은
                # 자식이 곧바로 떠서 띄움 막기를 비껴갔다. 갈래를 가리기 전에, 아무것도 남기기 전에 거절한다.
                return 409, f"{disposition.session_refusal(iid)} {disposition.SESSION_REFUSAL_HINT}"
            if replace.strip():
                # 판이 남은 판 장부 이슈를 새 번호로 갈아타는 것은 새 분할이다(이슈 #1779 D10 「어느 길로도」) — 새 이슈가
                # 서고 닫기 문지기는 원 이슈 닫기를 거절해 트랙이 두 이슈로 갈라진다. 아무것도 남기기 전에 거절한다.
                left = pan_ledger.unfinished(pan_ledger.parse_ledger(row["body"] or "") or [])
                if left:
                    return 409, ("--replace 거절 — 판이 남은 판 장부 이슈를 새 번호로 갈아타면 판이 새 이슈로 갈라진다"
                                 f"(남은 판: 판 {'·'.join(str(p.k) for p in left)}). 아무것도 만들지 않았다\n"
                                 + split_refusal(iid, bin_) + "\n"
                                 "다시 등록하려면 남은 판을 끝남·안 함으로 적은 뒤 --replace 를 다시 쳐라")
            if room:
                # 계정 여유 기다림(이슈 #20485 3-2) — 때 기다림과 같은 자리에서 가른다.
                try:
                    return _handoff_wait_room(conn, iid, title, body, bg, cond, pan, preset=preset)
                except sqlite3.Error as e:
                    return 500, f"저장하지 못했다: {e}"
            if wait_until:
                # 날짜 기다림(이슈 #1779 D3) — 판 장부가 있든 없든 같은 이슈가 기다린다(이슈 #20018). 새 번호를 따는 길로
                # 떨어지지 않게 갈래보다 먼저 가른다.
                try:
                    return _handoff_wait_until(conn, iid, title, body, bg,
                                               "" if wait_until == "1" else wait_until, cond, pan, preset=preset)
                except sqlite3.Error as e:
                    return 500, f"저장하지 못했다: {e}"
            do_push = wait_push == "1"
            do_merge = wait_merge == "1" and not do_push
            # 합격선 안 잔여는 새 번호를 안 딴다(이슈 #487). 판 장부만 있는 이슈도 같다(이슈 #1779 D2-3) — 장부가
            # 있어도 같은 이슈로 보내야 판을 새 이슈로 쪼개는 길이 다시 열리지 않는다. `--wait-merge` 도 같은
            # 이슈에서 자기 머지를 기다린다(`_handoff_wait_merge`).
            if (same_issue_track(row["body"]) and not outside.strip() and not replace.strip()):
                try:
                    if do_merge:
                        return _handoff_wait_merge(conn, iid, title, body, bg, preset=preset, launch=launch)
                    return _handoff_continue(conn, iid, title, body, launch,
                                             do_push, bg, preset=preset)
                except sqlite3.Error as e:
                    return 500, f"저장하지 못했다: {e}"
            # 여기부터가 새 번호를 따는 길이다(`--outside`·`--replace`·합격선 구획도 판 장부도 없음).
            # 부모의 wait:* 는 승계하지 않는다(_spawn_child 와 같은 이유) —
            # 이 판 몫의 대기는 아래 인자만이 단다. 판 밖 발사 표식(SPAWN_TAG)
            # 승계 여부는 아래에서 do_merge 다운그레이드가 끝난 뒤에 정한다
            # (최종 리뷰 FR-M3, F2 수리) — 여기서 미리 결정하면 머지가 이미
            # 끝나 do_merge 가 False 로 접히는 자식(등록만 되는 보통 후속과
            # 처지가 같다)이 표식을 낡게 물고 있는다.
            child_tags = _strip_wait(row["tags"])
            if outside.strip():
                # 판 밖 후속 표식(이슈 #1799) — 만들 때 함께 박는다(아래 `--no-launch` 표식과 같은 fail-closed). 이 자식은
                # 제 트랙을 시작해 부모의 다음 판·결정 이월·완주 판정에 안 섞인다(`tracker.track_of`). `--wait-merge` 만
                # 단 자식은 부모 합격선 안의 머지 대기 잔여라 달지 않는다 — 그건 부모의 다음 판이다.
                # 자동 수리 꼬리표(이슈 #20277)는 벗긴다 — 수리가 아닌 일이라, 물려받으면 이슈 목록에서 빠져 안 보인다.
                child_tags = tracker.norm_tags(",".join([t for t in child_tags.split(",") if t and t != tracker.REPAIR_TAG]
                                                        + [tracker.OUTSIDE_TAG]))
            if launch == "0":
                # 띄우지 말라는 표식(이슈 #1481)은 만들 때 함께 박는다 — 따로 달면 그 사이 실패가 표식
                # 없는 후속을 남겨 닫기 뒤 이어발사가 띄운다(#670 구멍, 머지 전 리뷰 Minor). fail-closed.
                child_tags = tracker.norm_tags(",".join(t for t in (child_tags, tracker.NO_LAUNCH_TAG) if t))
            box = bool(driver.pins())
            if box:     # API 구동기의 상자(이슈 #20643) — 새 번호는 `issue-new` 와 같이 등록만 하고 사람이 띄운다
                box_sid = tracker.src_planted()[2]
                box_from, why = disposition.box_origin(conn, box_sid)
                why = why or disposition.box_team_why(conn, box_sid, child_tags)
                if why:
                    return 409, f"{why}. 아무것도 만들지 않았다"
                launch, child_tags = "0", disposition.box_hold_tags(child_tags)
            parent_spawned = _is_spawned(row)
            new_id = tracker.create(conn, title,
                                    body=((body or "").strip() or body_default),
                                    tags=child_tags,
                                    parent_id=iid,
                                    # 크기(이슈 #703 크기 게이트) — 명시하면
                                    # 그 값, 안 주면 부모 승계(_spawn_child
                                    # 와 같은 계약).
                                    size=size or row["size"] or "M",
                                    projects=_parent_pids(conn, iid),
                                    # 출처(이슈 #619 A2) — `bin/issue-followup`
                                    # 이 헤더로 심은 `cli` 를 계보 라벨로 덮되
                                    # **세션 id 는 물려받는다**(세션 칸 생략).
                                    # 배지가 그 대화로 가는 값이 그거다.
                                    src=("child", f"#{iid} 인계 후속"),
                                    # 짝 기록(이슈 #20161 판 2) — 후속 이슈만 갖는다. 아래 부모 이슈의
                                    # 「넘김」 줄은 빈 값이다(그 줄이 짝으로 잡히면 글이 간 곳이 부모로 선다).
                                    src_mid=tracker.src_mid_now())
            if new_id is None:
                return 500, "후속 이슈를 만들지 못했다"
            driver.pin(conn, new_id)        # 본문이 상자의 글이다(이슈 #20637)
            out = [f"followup #{new_id} — {OPS_SVC_BASE}/issues/{new_id}"]
            # create commit 이후의 실패는 500("저장하지 못했다")으로 접지
            # 않는다 — 등록은 이미 사실이고, 그 거짓말을 믿은 재시도가 중복
            # 후속을 만든다(독립 리뷰 I1). 200 + warn 줄로 낸다.
            try:
                landed_kind = ROUND_NEXT
                if do_merge and _merge_already_landed(conn, iid):
                    do_merge = False
                    # 기다렸으면 머지 대기 깨우기(`batch._launch_waiter`)가 재개 회차로 띄웠다 — 착지 속도에 따라 성격이
                    # 갈리지 않게 바로 뜨는 이 갈래도 재개다(이슈 #20336 리뷰).
                    landed_kind = ROUND_RESUME
                    out.append("wait:merge 생략 — 이 이슈의 머지는 이미 "
                               "끝났다(대기 중 요청 없음), 보통 갈래로 흐른다")
                sess = tracker.sessions_for(conn, iid)
                last = sess[0] if sess else {}
                # 옵션 승계는 발사분 기준이다(이슈 #378) —
                # `last`(전체 최신 행)가 붙인 세션이면 발사 파라미터가
                # 전부 스키마 기본값이라, 그대로 읽으면 notify·skip_perms 가
                # 조용히 꺼진 채 뜬다(최종 리뷰 Important 2). 발사분이 없으면
                # 종전대로 `last` 로 떨어진다. 발사 여부는 발사분을 안 본다(이슈 #1481).
                last_launch = tracker.last_launch_session(conn, iid)
                do_launch = not do_push and not do_merge and launch != "0"
                if box:
                    disposition.box_record(conn, box_from, new_id, title, box_sid)
                    out.append("미발사 — 상자 안의 세션이 만든 이슈는 등록만 한다. 사람이 띄워야 뜬다. 이 이슈의 일을 다음 세션이 이어 갈 "
                               "것이면 `handoff-relay` 로 넘긴다")
                elif launch == "0":
                    # 띄우지 말라고 넘겼다(이슈 #1481) — 표식은 위 `create(tags=)` 가 이미 박았다(fail-closed).
                    # 대기 표식과 함께 줘도 이 표식이 이긴다.
                    out.append(f"미발사 — 표식 {tracker.NO_LAUNCH_TAG}: 어느 자동 길도 "
                               "이 후속을 안 띄운다(사람이 손으로 띄우면 떨어진다)")
                # 판 밖 발사 표식 예외 승계(이슈 #768 F2, 다운그레이드 뒤
                # 확정 — 최종 리뷰 FR-M3) — 부모가 판 밖 발사로 떴고, 이
                # 자식이 여전히 대기 표식을 물고 있거나(do_push·do_merge,
                # 위 다운그레이드 반영 뒤 값) 아래에서 **이 호출 안에서
                # 곧바로** 발사되면(do_launch) 물려준다 — 둘 다 사람 손 없이
                # 기계가 태우는 길이다. 등록만 되는 자식(둘 다 아니다)은
                # 벗긴다 — 사람이 나중에 볼 보통 후속과 처지가 같다.
                #
                # **`_inherit_child` 보다 먼저 커밋한다**(재수리 — 최종
                # 리뷰 재검토 Important 1) — `_inherit_child` 는 대기 표식
                # (wait:push·wait:merge)을 그 자리에서 커밋한다. 표식을
                # 그 뒤에(예전처럼) 달면, 그 사이의 `_inherit_child` 자신이나
                # 뒤이은 `add_log` 가 sqlite3.Error 로 실패해 이 try 가 warn
                # 200 으로 빠질 때 대기 표식만 남는다 — `batch.
                # resume_on_merge`/`resume_on_push` 는 대기 표식만 보고
                # 재개하므로, 그 세션은 재귀 금지 없이(RULE 프롬프트로) 뜬다.
                # "대기 표식이 있으면 판밖발사도 있다"를 이 함수가 어디서
                # 멈추든 지키려면 표식을 먼저 달아야 한다(fail-closed).
                # 발사보다 먼저 다는 것은 그대로다 — `_auto_launch` 가 다시
                # 읽는 행에 보여야 `followup_block(spawned=)` 가 금지 줄을
                # 고른다.
                if parent_spawned and (do_push or do_merge or do_launch):
                    tracker.add_issue_tag(conn, new_id, _spawn_tag(row))
                # 판에 정한 발사 옵션(이슈 #1400) — 아래 `_auto_launch` 보다 먼저다(그 발사가 이 값을 쓴다).
                if preset:
                    tracker.update(conn, new_id, **preset)
                _inherit_child(conn, iid, new_id, wait_push=do_push,
                               wait_merge=do_merge)
                tracker.add_log(conn, iid, f"{HANDOFF_MOVED_PREFIX}{new_id} 로 넘김")
                if do_push:
                    out.append("wait:push — 배치 push 감지 시 자동 재개한다, "
                               "지금은 발사하지 않는다"
                               + _preset_note(tracker.get(conn, new_id)))
                elif do_merge:
                    out.append("wait:merge — 이 이슈의 머지 완료 시 자동 "
                               "재개한다, 지금은 발사하지 않는다"
                               + _preset_note(tracker.get(conn, new_id)))
            except sqlite3.Error as e:
                return 200, "\n".join(out + [
                    f"warn: 등록 후 마무리 실패({e}) — 승계·자동 발사가 안 "
                    "됐을 수 있다. 재등록하지 말고 관제소에서 확인해라"])
            if do_launch:
                began = tracker._now()
                try:
                    line = _auto_launch(conn, new_id, last_launch or last, by="event", kind=landed_kind)
                    out.append(line + _park_pc(conn, new_id, _held_in(conn, new_id, line), last_launch or last, why="자동 이어발사", kind=landed_kind, at=began))
                except sqlite3.Error as e:
                    # _auto_launch 내부 SELECT 실패 — 발사 여부만 불명이다.
                    out.append(f"launch-failed: DB 조회 실패({e}) — 후속 "
                               "이슈는 등록됐다, 발사는 관제소에서")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    return 200, "\n".join(x for x in out if x)


def _row_user(row):
    """세션 행(dict·`sqlite3.Row`·None)의 `user_id` — 없거나 못 읽으면 None."""
    try:
        return row["user_id"] if row else None
    except (KeyError, IndexError, TypeError):
        return None


# 사람 발사 자리 거절의 꼬리 안내.
_NO_PLACE_HINT = "세션은 뜨지 않았다 — 까닭을 고친 뒤 다시 띄운다"


def _no_place_alert(e):
    """발사 자리 거절(`repos.NoLaunchRepo`) 카드."""
    reason = str(e) or e.__class__.__name__
    return ui.alert("발사를 거절했다", reason, _NO_PLACE_HINT)


def _migrate_hold_line(row):
    """옮기는 중인 이슈(태그 `hold:migrate`, 이슈 #1165 A8)면 발사 거절 줄, 아니면 빈 값. 태그는 전환일 1단계
    (`migrate plan --mark`)가 붙이고 사람이 떼면 풀린다 — 옮길 이슈에 세션이 새로 뜨면 묶음을 만든 뒤의 기록이 팀
    콘솔로 가지 않는다. 대기열(`tracker.triage_chip`)은 이 표식을 「대기(옮기는 중)」로 세워 애초에 고르지 않는다 —
    여기 거절은 대기열 밖 길(재개·이어발사·화면)의 몫이다.

    머지 수리 발사(`merge_worker.launch_repair`)는 이 표식을 보지 않는다. spec 6.1 은 **표식이 먼저(1단계), 큐 비우기가
    그다음(2단계)**이라 큐를 비우는 동안 표식이 이미 붙어 있다 — 수리까지 막으면 2단계가 끝나지 않는다."""
    if row and tracker.MIGRATE_HOLD_TAG in (row.get("tags") or "").split(","):
        return (f"launch-blocked: 팀 콘솔로 옮기는 중이다(태그 {tracker.MIGRATE_HOLD_TAG}) — "
                "옮긴 뒤에는 팀 콘솔에서 발사한다")
    return ""


def cli_bin_for(principal):
    """서버 응답 글에 적을 CLI 경로 — `config.CLI_BIN`. `principal` 은 부르는 쪽 꼴을 지키려고 받기만 한다."""
    return config.CLI_BIN


def _inherited_skip_perms(last, d, conn=None):
    """자동 발사의 권한 확인 생략 값(0/1) — `last` 가 발사분이면 그 값, 아니면 설정 `launch.skip_perms`(이슈 #1892).

    발사분은 `skip_perms` 키가 있고 `origin` 이 없거나 `'launch'` 인 것이다 — 옵션 dict(조정 발사·재개 옵션)는
    `origin` 을 안 싣는다. 팀으로 올리며 발사분을 복사한 행(`origin='promote'`, `tracker.is_launch_copy` — `conn` 이
    있어야 잰다)도 발사분이다(이슈 #20080 — 올린 뒤 새 번호의 재발사가 사람이 고른 값을 잇는다). `commit`·`attach`·
    `inherit`·`repair` 행, 붙인 세션의 복사 행과 빈 `last` 는 사람이 고른 값이 아니라 설정으로 떨어진다
    (`_auto_launch` 독스트링 skip_perms 문단)."""
    last = last or {}
    origin = last.get("origin") or "launch"
    if "skip_perms" in last and (origin == "launch" or (
            origin == "promote" and conn is not None and tracker.is_launch_copy(conn, last))):
        return 1 if last["skip_perms"] else 0
    return 1 if d["launch.skip_perms"] else 0


# 회차 성격(이슈 #20336) — 자동 발사를 부르는 자리가 `_auto_launch(kind=)` 로 밝힌다(`by` 로는 안 갈린다 — `event` 가
# 후속·다음 판·push·머지 재개·판 밖을 다 덮는다). 자리 목록은 `tests/test_launch_round_kind.py` 의 표가 정본이다.
ROUND_NONE = ""
ROUND_NEXT = "next"
ROUND_RESUME = "resume"
# `issue-new --now` 의 첫 발사 둘(이슈 #20432) — 세션이 찾아 띄운 것은 제 설정 칸을, 사람이 바란 것은 일반 기본값을 쓴다.
ROUND_SPAWN = "spawn"
ROUND_ASKED = "asked"
# 성격마다 갈래 설정 칸 — 키는 글자 그대로 적는다(설정 키 grep 그물 `test_every_key_has_a_reader_outside_registry`).
ROUND_KEYS = {ROUND_NEXT: {"model": "launch.next_model", "effort": "launch.next_effort"},
              ROUND_RESUME: {"model": "launch.resume_model", "effort": "launch.resume_effort"},
              ROUND_SPAWN: {"model": "launch.spawn_model", "effort": "launch.spawn_effort"}}
NEXT_SRC = "이어 회차 설정"
RESUME_SRC = "재개 회차 설정"
SPAWN_SRC = "「세션이 찾아 띄울 때」 설정"
ROUND_SRC = {ROUND_NEXT: NEXT_SRC, ROUND_RESUME: RESUME_SRC, ROUND_SPAWN: SPAWN_SRC}
ROUND_LABEL = {ROUND_NEXT: "이어 회차", ROUND_RESUME: "재개 회차",
               ROUND_SPAWN: "세션이 찾아 띄움", ROUND_ASKED: "요청으로 띄움"}

# 계정 여유 대기(이슈 #20259 설계 4.3) — 자동 발사가 계정 여유에 막혀 맡긴 사건과 로그 머리, 맡길 때 `last` 에서 남기는 칸.
# 칸은 `_auto_launch` 가 `last` 에서 읽는 것 전부다(`_inherited_skip_perms`·`_launch_opts_from`·`_row_user`).
ACCT_WAIT_EV = tracker.ACCT_WAIT_EV       # 정의는 tracker(이슈 #20485 3-2 — `reserve.room` 이 읽는다)
ACCT_WAIT_HEAD = "[계정 여유 대기]"
API_WAIT_HEAD = "[API 자리 대기]"
_PARK_KEYS = ("id", "origin", "ctx_max", "model", "effort", "skip_perms", "notify", "auto_next", "user_id")


def _park_last(last):
    """맡길 `last` — `_PARK_KEYS` 칸 가운데 JSON 에 그대로 실리는 값만. `None` 은 그대로 None(부모 없는 발사)."""
    if last is None:
        return None
    d = dict(last)
    return {k: d[k] for k in _PARK_KEYS if k in d and (d[k] is None or isinstance(d[k], (str, int, float, bool)))}


def _park_acct(conn, iid, held: str, detail: dict) -> bool | None:
    """계정 여유나 API 자리, 저절로 풀리는 구동기의 거절에 막힌(`held`) 자동 발사를 맡긴다 — 표식(`launchgate.line_tag`)을 새로 달았으면 True 이고 그때만 로그·사건을 남긴다.

    이미 줄에 서 있으면(5분 tick 이 같은 길을 되풀이) 로그도 사건도 새로 안 남기고 False 다. 사람이 시킨 길(`answer`·`hand`)이면 마지막 사건의 값만
    제 것으로 갈아, 줄의 제자리를 지키면서 뜰 때는 사람의 길로 뜬다. 사람이 고르고 누른 값(`press`, `_wait_slot`)은 다시 누른 것만 간다.
    까닭이 바뀌었으면 표식도 바꾼다. 못 맡겼으면 None 이고, 예외를 올리지 않는다(`_auto_launch` 계약).

    표식·로그·사건 셋은 한 트랜잭션이다 — 표식만 남고 사건이 빠지면 `batch.resume_on_acct` 가 다시 띄울 인자가 없어
    이슈가 조용히 서 있다. 그래서 detail 은 쓰기 **앞에서** 글로 만들고(JSON 에 안 실리는 값이면 아무것도 안 쓰고 None),
    쓰기 중 DB 오류면 셋을 함께 되돌린다. 부르는 쪽이 커밋 않은 쓰기는 먼저 커밋한다 — 되돌림이 그것까지 지우지 않게
    (전에는 표식 쓰기의 커밋이 그것을 함께 커밋했다)."""
    try:
        detail_json = json.dumps(detail, ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    try:
        if conn.in_transaction:
            conn.commit()
        if tracker.in_line(tracker.get(conn, iid)):
            tracker.line_mark(conn, iid, launchgate.line_tag(held), commit=False)
            press = "press" in detail
            if press or detail.get("by") in ("answer", "hand"):
                n = conn.execute("UPDATE session_event SET detail=? WHERE id=(SELECT MAX(id) FROM session_event WHERE issue_id=? AND kind=?)"
                                 + ("" if press else " AND json_extract(CASE WHEN json_valid(detail) THEN detail END, '$.press') IS NULL"),
                                 (detail_json, iid, ACCT_WAIT_EV)).rowcount
                if press and not n:             # 표식만 있고 맡긴 사건이 없던 이슈
                    tracker.add_event(conn, ACCT_WAIT_EV, issue_id=iid, detail=detail_json, commit=False)
            conn.commit()
            return False
        if not tracker.add_issue_tag(conn, iid, launchgate.line_tag(held), commit=False):
            return False
        head = API_WAIT_HEAD if launchgate.is_slot(held) else ACCT_WAIT_HEAD
        tracker.add_log(conn, iid, f"{head} {held} — {launchgate.when(held)} 관제소가 다시 띄운다", commit=False)
        tracker.add_event(conn, ACCT_WAIT_EV, issue_id=iid, detail=detail_json, commit=False)
        conn.commit()
    except sqlite3.Error:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        return None
    return True


PC_PARK_TAIL = f" ({farwait.TAIL})"


def _held_in(conn, iid, line):
    """자동 발사 줄이 막힌 까닭, 막힌 줄이 아니면 None. 조정자를 부른 줄은 `launch-blocked:` 라 칸의 PC 를 기다리라는 것만 까닭으로
    읽는다(`batch._call_waits`, 이슈 #20676)."""
    held = launchgate.held_why(line)
    if held is not None or not (line.startswith("launch-blocked") and sessguard.waits(line)):
        return held
    import batch     # 지연 import — `_wake_unblocked` 와 같다
    pc = batch._call_waits(conn, tracker.get(conn, iid), line)
    return sessguard.wait_why(pc) if pc else None


def _park_pc(conn, iid, held, last, *, why, by="event", kind=ROUND_NONE, auto_next=True, caller="", lease_kind="", at=""):
    """다른 PC 때문에 막힌 자동 발사를 맡긴다(`farwait`, 이슈 #20676) → 그 줄에 붙일 꼬리, 맡길 까닭이 아니거나 못 맡겼으면 빈 글. 관제소가 다시 밀
    자리가 따로 없는 길만 부른다: 이어달리기, 닫기 뒤 다음 판, 후속의 바로 발사, 선행이 풀린 대기자, push 재개. 기다려도 안 풀리는 까닭(`sessguard.waits`)은 안 맡긴다.
    `at` 은 띄우기 시작한 때다 — 떴는지 모르던 것이 맡기기 전에 뜬 것으로 밝혀졌으면 그 회차가 맡긴 것보다 먼저가 아니어서 다시 안 띄운다
    (`batch._pc_settled`). 띄우지 않고 막혔으면 비운다. 예외를 올리지 않는다."""
    if not held or not sessguard.waits(held):
        return ""
    try:
        pc = coord.slot_pc(conn) if coord.is_coord(tracker.get(conn, iid)) else sessguard.far_at(conn, iid)[0]
    except (sessguard.RegistryError, sqlite3.Error):
        pc = ""
    try:
        farwait.put(conn, iid, pc=pc, why=held, at=at or tracker._now(), round={
            "by": by, "why": why, "last": _park_last(last), "auto_next": bool(auto_next), "caller": caller or "", "lease_kind": lease_kind or "",
            "kind": kind or ROUND_NONE})
    except (sqlite3.Error, TypeError, ValueError):
        return ""
    return f" ({farwait.tail(held)})" if tracker.WAIT_PC_TAG in (tracker.get(conn, iid)["tags"] or "").split(",") else ""


def _auto_mode(conn, row, *, by, kind):
    """자동 발사 한 회차의 방향(이슈 #20611) — 권한 모드로 내리기 전 값이고, 이슈에 적히는 것이 이 값이다. 처음 뜨는 회차의 설정 칸은 승인 대기열(`by="queue"`)과 부탁받은 일(`ROUND_ASKED`)이
    「자동 발사 방향」, 세션이 찾아 띄운 일(`ROUND_SPAWN`)이 「세션이 찾아 띄울 때 방향」이고 나머지는 앞의 일을 잇는 것이라 안 본다.
    고르는 차례는 `launchmode.auto`. 방향이 없는 이슈(조수·임시 조수·일반 대화)는 발사문이 방향을 안 보므로 `do` 다."""
    if not launchmode.takes_mode(row):
        return "do"
    first = "spawn" if kind == ROUND_SPAWN else "auto" if by == "queue" or kind == ROUND_ASKED else ""
    return launchmode.auto(conn, row, first=first)


def _record_mode(conn, iid, mode):
    """방금 뜬 회차의 방향을 이슈에 적는다(이슈 #20611) — 머지 승인 막이와 다음 회차가 이 칸을 읽는다. 세션이 곧 머지를 올릴 수 있어
    세션 id 를 읽자마자 부르고, 안 뜬 발사는 안 적는다. 실패해도 예외를 안 올린다(`_mark_doing` 과 같은 까닭) — 이슈 로그 한 줄로
    알린다."""
    mine = not conn.in_transaction
    try:
        launchmode.record(conn, iid, mode)
    except sqlite3.Error as e:
        try:
            if mine and conn.in_transaction:
                conn.rollback()
            tracker.add_log(conn, iid, f"[방향 기록 실패] 세션은 떴는데 방향 {mode} 를 못 적었다 — {_exc_line(e)}")
        except sqlite3.Error:
            pass


DRIVER_REFUSED_HEAD = "[구동기 거절]"


def driver_alert(why, what):
    """고른 구동기가 새 발사를 거절한다고 사람에게 알린다(이슈 #20632) — 관제소 전체의 까닭이라 이슈마다가 아니라 하루 한 통이다.
    `what` 은 못 뜬 것(「#12 의 자동 발사」 꼴)이다. 구동기가 이미 알린 거절(`driver.told`)이면 보내지 않는다."""
    if driver.told(why):
        return
    try:
        notify.emit("launch_blocked", "⛔ 고른 구동기를 못 써 자동 발사가 안 뜬다",
                    body=f"{why}. {what}부터 막혔고, 구동기가 돌아올 때까지 다른 이슈도 안 뜬다",
                    url=f"{OPS_SVC_BASE}/settings?at=driver.on", prio=4, tags=["no_entry"],
                    dedup=f"driver_block:{tracker._now()[:10]}", dedup_sent_only=True, lane="alert", about="구동기",
                    # 폰 본문은 `gist`(60자)로 짓는다 — 까닭의 첫 문장까지 싣는다
                    gist=f"{what}부터 막힘 — {why.split('. ')[0]}")
    except Exception:  # noqa: BLE001 — 알림이 발사 결과를 바꾸면 안 된다
        pass


def _driver_blocked(conn, iid, why):
    """구동기의 거절로 막힌 자동 발사의 응답 한 줄. 로그는 이슈마다 하루 한 줄이다 — 표식을 지킨 길이 tick 마다 다시 묻는다."""
    try:
        if not conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND at>=? AND text LIKE ? LIMIT 1",
                            (iid, tracker._now()[:10], DRIVER_REFUSED_HEAD + "%")).fetchone():
            tracker.add_log(conn, iid, f"{DRIVER_REFUSED_HEAD} {why[:200]}")
    except sqlite3.Error:
        pass
    driver_alert(why, f"#{iid} 의 자동 발사")
    return f"launch-blocked: {why[:160]} (까닭을 고친 뒤 발사는 관제소에서)"


def tell_pin(conn, iid, why):
    """구동기 표식에 막힌 자동 발사(`driver.pin_refusal`, 이슈 #20637)를 사람에게 알린다 — 이슈 로그 한 줄과 알림 한 통. 그 이슈에 세션이 새로
    뜨기 전에는 다시 안 알린다. 막힌 길은 tick 마다 다시 묻고, 구동기 설정이 돌아오면 그 길이 띄운다. 갈 PC 에 갖출 것이 모자란 것은 `farwait.tell` 이다."""
    if farwait.short_of(why):
        return farwait.tell(conn, iid, why)
    try:
        if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND text LIKE ? AND at>="
                        " COALESCE((SELECT MAX(created) FROM issue_session WHERE issue_id=? AND origin='launch'), '') LIMIT 1",
                        (iid, f"{DRIVER_REFUSED_HEAD} {driver.PIN_HEAD}%", iid)).fetchone():
            return
        tracker.add_log(conn, iid, f"{DRIVER_REFUSED_HEAD} {why}")
        row = tracker.get(conn, iid)
    except sqlite3.Error:
        return
    try:
        notify.emit("launch_blocked", f"⛔ 사람이 띄울 판: #{iid} {row['title'] if row else ''}", body=why,
                    url=f"{OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, tags=["no_entry"],
                    about="", gist=f"#{iid} 자동 발사가 막혔다 — 상자 안에서 쓴 글이 있어 사람이 띄운다")
    except Exception:  # noqa: BLE001 — 알림이 발사 결과를 바꾸면 안 된다
        pass


def _road(pc, row, *, user=None, **tie):
    """`dispatch.run_claude` 에 더 주는 칸 — 발사가 다리를 지날 때만 있다(다른 PC, 또는 `[pc] loopback_errand` 를 켠 이 PC, 이슈 #20676).
    `tie` 는 떴는지 모르게 된 띄우기가 뜬 것으로 밝혀졌을 때 회차를 세울 값이다(`bind_settled`). 띄울 때의 상태와 대기 표식도 싣는다."""
    import pclink               # 함수 안 — 다리를 지날 때만 쓴다
    if not pc and not pclink.loopback_errand():
        return {}
    tags = (row["tags"] or "").split(",")
    return {"pc": pc, "tie": {**tie, "user": user if user is not None else tracker.src_user_now(), "state": row["state"],
                              "waits": [t for t in ("wait:push", "wait:merge") if t in tags]}}


def _spot_why(conn, iid, pc, pick=None):
    """`pc` 에 띄우는 까닭(`_log_pc` 에 넘길 글), 고를 것이 없었으면 빈 글. 회차가 서면 답이 달라지니 띄우기 **앞에** 부른다. `pick` 은 폼이 보낸
    PC(`dispatch.pick_pc` 의 값)다. 사람이 안 골라도 PC 이름을 보내는 폼은 앞 회차를 잇는 단추뿐이라(`launch_marks`, `LaunchPcs.named`), 그 까닭일 때만
    고른 것으로 안 친다. 저절로 고를 곳과 같은 PC 를 고른 것은 고른 것이다."""
    try:
        spot = sessguard.launch_spot(conn, iid)
    except sessguard.RegistryError:
        spot = None
    if spot and spot.pc == pc and (pick is None or spot.why in ("", sessguard.LAST_WHY)):
        return spot.why
    return PICKED_WHY if pick is not None else "관제소가 골랐다" if pc else ""


PICKED_WHY = "내가 골랐다"


def _log_pc(conn, iid, pc, why):
    """세션을 띄운 PC 와 고른 까닭(`_spot_why`) 한 줄(이슈 #20676). 고를 것이 없었으면 안 적는다."""
    if pc:
        farwait.eased(conn)         # 거기 떴다 — 갖춰진 것이 다시 모자라지면 새로 알린다
    if not why:
        return
    try:
        tracker.add_log(conn, iid, f"[띄운 PC] {pc or '관제소 PC'} — {why}")
    except sqlite3.Error:
        pass


def bind_settled(conn, r, got):
    """떴는지 모르던 띄우기(`work` 행 `r`)가 뜬 것으로 밝혀졌을 때 그 세션을 이슈의 회차로 세운다 — `errand.settle` 의 `bind`, `got` 은 발사의
    결과다. 발사 길(`_auto_launch`·`_launch_core`)이 뜬 뒤에 하는 일을 `tie`(`_road`)로 뒤늦게 한다. 두 번 불러도 한 번이고, 못 하면 예외가 올라 다음
    정산이 다시 부른다.

    머지 수리(`tie.origin`)는 `repair` 행으로 선다 — 이슈의 상태, 방향, 깨우기 표식은 안 건드린다.

    그 사이에 바뀐 것을 덮지 않는다. 닫힌 이슈는 다시 열지 않고, 그 세션이 벌써 이 이슈에 적은 것이 있으면 상태와 표식은 그 세션이 고친
    것이라 둔다. 닫힌 이슈의 세션(수리는 빼고)이나 이 이슈의 다른 산 세션과 함께 돌고 있으면 사람에게 알린다 — 어느 것도 끄지 않는다."""
    p, iid, bg = r["payload"], r["issue_id"], got.get("id8") or ""
    row = tracker.get(conn, iid) if iid and bg else None
    if row is None:
        return
    have = [s for s in tracker.sessions_for(conn, iid) if s["bg_id"] == bg]
    if any(s["origin"] in ("launch", "repair") for s in have):
        return
    tie, pc = p.get("tie") or {}, got.get("pc") or ""
    auto, caller, where = bool(tie.get("by")), tie.get("caller") or "", sessguard.pc_label(pc or mirror.LOOP)
    closed = row["state"] == "done" and tie.get("origin") != "repair"       # 수리는 닫힌 이슈 위에서 뜬다
    rows = sessguard.registry_rows()
    others = [s for s in sessguard.live_bound(conn, iid, rows) if s["bg"] not in (bg, caller)]
    said = conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND src_session=? AND at>=? LIMIT 1", (iid, bg, r["created"])).fetchone()
    if (closed or others) and any(x["bg"] == bg for x in rows):
        notify.emit("launch_blocked", f"⛔ 떴는지 모르던 세션이 돌고 있다: #{iid} {row['title']}",
                    body=f"{where} 의 세션 {bg} — " + ("이슈는 그 사이 닫혔다" if closed else f"그 사이 다른 세션도 떴다({sessguard.describe(others)})")
                         + ". 아무것도 끄지 않았다, 필요 없는 쪽을 꺼라",
                    url=f"{OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, tags=["no_entry"], lane="alert",
                    dedup=f"settled_live:{r['id']}", about="",
                    gist=f"{where} 에 세션이 돌고 있다 — " + ("이슈는 닫혔다" if closed else "다른 세션도 떴다"))
    if tie.get("origin") == "repair":       # 머지 수리는 이슈의 회차가 아니다 — `merge_worker.launch_repair` 가 뜬 뒤에 적는 것만 적는다
        if have:
            tracker.detach_session(conn, bg, iid)
        tracker.add_session(conn, iid, got.get("via") or p.get("display") or "", next((s["claude_sid"] for s in have), ""), bg,
                            skip_perms=p.get("skip_perms"), origin="repair", pc=pc, at=r["created"])
        tracker.add_log(conn, iid, f"[머지 수리 발사] {tie.get('branch') or ''} — 세션 {bg}(떴는지 모르다가 {where} 에서 찾았다)")
        return
    if tie.get("lease") and caller and not closed and all(x["new_bg"] != bg for x in tracker.leases_open(conn, iid)):
        sessguard.open_lease(conn, iid, tie["lease"], caller, bg)
    left = bool(pc) and r["created"] <= tracker.moves_done(conn, iid).get(pc, "")       # 시킨 뒤에 이슈를 옮겼다 — 이 세션은 격리가 멈추고 맡긴 회차는 새 PC 의 것이다
    if have:                    # 훅이나 명령이 먼저 붙였다 — 발사 칸이 빈 행이라 다시 세운다
        tracker.detach_session(conn, bg, iid)
    tracker.add_session(conn, iid, got.get("via") or p.get("display") or "", _resolve_sid(bg) or next((s["claude_sid"] for s in have), ""), bg,
                        auto_next=tie.get("auto_next") or 0, ctx_max=tie.get("ctx_max") or p.get("ctx_max") or 70,
                        model=p.get("model") or "-", effort=p.get("effort") or "-", skip_perms=p.get("skip_perms"),
                        perm_mode=p.get("perm_mode") or "", notify=tie.get("notify"), auto=auto, user=tie.get("user"),
                        launch_by=tie.get("by") or "", pc=pc, at=r["created"], once=True)
    if not left:
        _covered(conn, iid, r["created"])     # 맡겨 둔 회차가 바로 이것이다. 띄운 뒤에 온 답만 남는다
    if any(s["keep"] for s in have):
        _keep_session(conn, iid, bg)
    tracker.add_log(conn, iid, f"{LAUNCH_LATE_HEAD} 떴는지 모르던 세션 {bg} 이 {where} 에 떴다 — " + ("이슈는 그 앞에 다른 PC 로 옮겨 가 이 세션을 멈춘다" if left else "이 이슈의 회차로 세웠다"))
    _log_pc(conn, iid, pc, tie.get("pc_why") or (PICKED_WHY if tie.get("picked") else sessguard.LAST_WHY if pc else ""))
    if closed or left:
        return
    if said:
        # 띄울 때 있던 `wait:push`·`wait:merge` 도 둔다 — 그 세션이 다시 건 것과 못 가린다. 옛것이었으면 이 회차가 끝난 뒤의 push 나 착지가 한 회차를
        # 더 띄울 수 있다. 떼면 세션이 기다리는 깨우기를 잃는다
        tracker.update(conn, iid, state="doing", expect={"state": "open"})
    else:
        _record_mode(conn, iid, tie.get("mode") or "")
        _mark_doing(conn, iid, row, auto=auto or tie.get("state") != "hold")
        for tag in tie.get("waits") or () if auto else ():
            tracker.claim_issue_tag(conn, iid, tag)
    keep_if_secretary(conn, iid, row, bg)
    if not tracker.is_chat(row):
        plainchat.launched(conn, iid)


def _with_model(fn):
    """`fn(conn, iid, row, opts, …)` 안의 모든 물음(발사 자리, 폴더 신뢰, PC, 구동기)을 `opts` 의 모델로 띄우는 일로 답하게 한다."""
    @functools.wraps(fn)
    def run(conn, iid, row, opts, *a, **kw):
        with driver.choosing(int(iid), opts["model"] or "-"):
            return fn(conn, iid, row, opts, *a, **kw)
    return run


def _with_auto_model(fn):
    """`_auto_launch` 의 모든 물음을 거기서 고를 모델로 답하게 한다."""
    @functools.wraps(fn)
    def run(conn, new_id, last, *a, **kw):
        @functools.cache
        def model():
            row = tracker.get(conn, new_id)
            return auto_model(conn, row if kw.get("use_preset", True) or coord.is_coord(row) else None, last, kw.get("kind") or ROUND_NONE)
        with driver.choosing(int(new_id), model):
            return fn(conn, new_id, last, *a, **kw)
    return run


@_with_auto_model
def _auto_launch(conn, new_id, last, auto_next=True, why="자동 이어발사",
                 prompt_override="", perm_mode="", caller="", lease_kind="",
                 skip_perms_override=None, use_preset=True, by="event",
                 acct_park=True, acct_note=None, kind=ROUND_NONE):
    """후속 이슈에 새 세션 자동 발사(이슈 #30 추가요건 — "끝날 때까지").
    why(이슈 #107 7항)는 push 재개(batch.resume_on_push)가 같은 발사 경로를 쓰기 위한
    매듭이다. auto_next 는 새 발사 행에 박제만 한다 — 넘기는 세 길(닫기 뒤 다음 판·
    이어달리기·인계 후속)이 그 값을 게이트로 읽던 것을 이슈 #1481 에서 걷었다.

    **by 는 자동 발사 문(`launchgate.block`, 이슈 #20018)에 댈 길 이름이다** — 부르는 자리마다의 값은
    `tracker.launch_queue` 주석이 정본이다. 고르는 쪽이 이미 물었어도 발사 바로 앞에서 한 번 더 묻고, 막히면
    `launch-held: <까닭>` 을 돌려준다. 막힌 것은 실패가 아니라 로그도 알림도 남기지 않는다.

    **계정 여유(`launchgate.acct_block`, 이슈 #20259)는 `block()` 바로 다음 한 자리에서 묻는다.** 막히면
    `acct_park` 이면 이 호출을 맡긴다 — `wait:acct` 를 달고 `[계정 여유 대기]` 로그와 `acct_wait` 사건(detail 에 다시
    띄울 인자 — `caller`·`lease_kind` 까지)을 처음 한 번만 남긴다(`_park_acct`). `acct_note` 는 그 사건의 `wake` 칸에 그대로 실린다.
    `acct_park` 가 거짓이면 줄만 돌려준다 — 다시 고르는 길이 따로 있는 자리 셋과, 맡긴 것을 다시 띄우는 `batch.resume_on_acct`
    (다시 막히면 표식만 되달아 줄의 제자리를 지킨다)다. 목록은 `tests/test_launchgate.py::test_park_off_sites` 다.

    prompt_override(이슈 #142 2항 — 예약 발사): 예약 시점에 사람이 직접 고친
    프롬프트가 있으면 그 본문을 쓴다(빈 값이 기본 — session_prompt 재생성).
    예산·인계 지침(followup_block)은 어느 쪽이든 발사 시점에 덧붙는다.
    부모 발사 옵션(ctx_max·model·effort·skip_perms·notify)을 승계하고 auto_next 는
    인자 그대로 박제한다. skip_perms·notify 도 승계다(이슈 #45 결정, 스펙
    2026-08-17 D) — 사슬은 같은 작업의 연속이고, 사람이 발사 시점에 명시 체크한
    값이 사슬을 타고 내려간다(model·ctx 와 같은 원칙. 사슬 중간에 위험
    플래그나 알림 opt-in 이 조용히 꺼지면 후속 회차만 권한 프롬프트에 걸려
    고착되거나, 완주해도 알림이 안 온다). add_session 은 auto=True 로 불러
    이벤트를 `auto_launch` 로 남긴다. 반환은 응답에 실을 한 줄 — 실패해도
    예외를 올리지 않는다(등록은 이미 성공, 발사만 사람 몫으로 남는다).

    **perm_mode 는 `last` 에서 승계하지 않는다**(이슈 #197, 독립 리뷰). plan 은
    "*이 이슈는* 설계까지만" 이라는 이슈 단위 표기라, 후속·다음 판·push 재개로
    번지면 사람이 구현하려고 연 이슈가 설계 세션으로 떠서 자리를 차지한다.
    쓰려면 부르는 자리가 명시 인자로 넘긴다.

    **방향은 `_auto_mode` 가 고른다**(이슈 #20611) — 이슈에 적힌 방향, 처음 뜨는 회차의 설정 칸, 이 이슈를 낳은 이슈의 승인
    방향, 설정 「방향」 차례다. 발사문 본문과 꼬리가 같은 값을 받고, 세션이 뜨면 이슈에 적는다(`_record_mode`).
    권한 모드 plan 은 발사문만 「설계까지」로 내리고 적는 값은 안 바꾼다 — 사람이 고른 방향이 아니다.

    **model·effort 는 칸마다 판에 정한 값 → 갈래 값 → `last` → 설정 기본 순이다**(이슈 #1400·#20336,
    `_launch_opts_from` 한 자리). 판에 정한 값은 이슈 행의 `launch_model`·`launch_effort`(비지 않고 목록 안)다.
    갈래 값은 이 발사의 회차 성격 `kind`(`ROUND_NEXT` 이어 회차·`ROUND_RESUME` 재개 회차, 부르는 자리가 밝힌다)에
    맞는 설정 칸(`launch.next_*`·`launch.resume_*`)이고 「물려받기」면 건너뛴다 — 성격 없음(`ROUND_NONE`, 기본값)이면
    그 단이 없다. `use_preset=False` 는 첫 단을 끈다 — 조정자가 원장에 조각마다 적은 값으로 띄우는
    `handle_coord_launch_api` 가 쓴다(발사 시점의 명시 선택이 이긴다는 결정). 성격이 있거나 판에 정한 값을 쓴
    발사는 이슈 로그에 `[발사 옵션]` 한 줄을 남긴다(`_log_launch_rule`). 계정 여유로 맡기면 `kind` 도 사건에 실려
    `batch.resume_on_acct` 가 같은 성격으로 다시 부른다.

    **설정 기본(`launch.model`·`launch.effort`·`launch.ctx_max`)은 빈칸만 채운다 — `last` 가 이긴다**(이슈 #240
    C5). ctx_max·model·effort 는 앞의 단에서 안 정해진 칸이 부모 세션 행에 값이 없거나(옛 행) 목록 밖일
    때만 `defaults.load(conn, "launch")` 로 떨어지고, auto_next 는 설정을 **안 본다**(last 승계뿐 — 사슬 중간에서
    설정 변경만으로 자동 사슬이 조용히 켜지는 경로를 만들지 않는다). cwd 는 세션 행에 없어 등록 저장소
    자리다(`dispatch.launch_place`).

    **skip_perms 는 발사분이 고른 값만 승계하고, 없으면 설정 `launch.skip_perms` 다**(이슈 #1892,
    `_inherited_skip_perms`). 발사분은 사람이 띄울 때 고른 행(`origin='launch'`)이나 그 값을 담은 옵션
    dict 다. 관제소가 띄우지 않은 행(`commit`·`attach`·`inherit`)의 0 은 스키마 기본값일 뿐이고 수리
    행(`repair`)의 1 은 머지 워커가 고른 값이라, 어느 쪽도 사람의 선택이 아니다 — 그 값을 승계하면
    사람이 bypass 로 띄운 대화형 세션의 후속이 auto 로 떠 분류기에 막혀 승인 대기로 선다(#1892 실측
    87건). 사용자 결정(2026-11-17): 설정 기본값이 곧 사람의 선택이다.

    **notify 는 다르다(최종 리뷰 I3)** — `last` 에 값이 있으면(키가 있으면,
    real 세션 행은 스키마 기본값이라도 늘 있다) 그 값이 이긴다는 원칙은
    같지만, 키 자체가 없을 때(부모가 없는 큐 발사 `last=None`, 또는 발사분
    없는 `last={}`)는 `d["launch.notify"]` 로 떨어진다 — ctx_max·model·
    effort 와 같은 그룹이다. auto_next·skip_perms 와 갈리는 이유는 위험
    급이 다르기 때문이다: 잘못 켜져서 손해는 알림 한 통이고, 잘못 꺼져서
    손해는 멈춘 세션을 아무도 모르는 것이다 — 사슬 자동화·권한 우회처럼
    "설정 변경 하나로 몰래 위험해지는" 경로가 아니다.

    **skip_perms_override(이슈 #703 큐 발사, 컨트롤러 룰링 — 수리 라운드 1)**:
    `None` 이 아니면 `last` 승계를 이기고 그 값을 그대로 쓴다. `last=None`
    인 큐 발사는 승계할 부모가 없어 위 규칙대로면 skip_perms 가 늘 0(권한
    프롬프트 켜짐)으로 떨어지는데, `batch.py` 의 session 갈래 잡들이 이미
    같은 이유로 `skip_perms=True` 를 명시한다("무인 발사다 — 권한은 명시
    bypass... 안 주면 세션이 홈에서 auto 모드로 떠 분류기가 git status 같은
    일상 명령까지 막고... 막힌 세션은 push 를 사람에게 떠넘기거나 조용히
    서 있다"). 큐 발사는 그 전례와 같은 무인 발사이면서 사람 게이트가 하나
    더 있다(판정 owner='claude' 를 이미 사람이 확정했다) — 이 인자가 없으면
    사람이 없는 순간 발사된 세션이 권한 프롬프트에 걸려 조용히 멈추고,
    발사 기록만 남고 일은 안 된다. **`perm_mode` 와는 별개 축이다** —
    바로 위 문단대로 `perm_mode` 는 이슈 단위 표기라 애초에 `last` 에서
    승계하지 않으므로, 이 인자가 그 규칙을 건드리지 않는다(perm_mode 가
    있으면 여전히 skip_perms 를 0 으로 되접는 상호배타는 그대로다). 인자를
    안 주는 나머지 호출자(큐 발사 밖 전부 — 자리 목록은 `tracker.launch_queue`
    주석)는 `None` 기본값이라 위 승계 규칙(`_inherited_skip_perms`)을 탄다.

    caller·lease_kind(이슈 #487 → #841): 가드는 `sessguard.clear_for_launch` 다 —
    한 이슈에 산 세션은 하나다. caller 가 빈 진짜 자동 발사는 쉬는 관제소 세션은
    정지를 확인한 뒤 띄우고, 일하는 세션·사람이 띄운 세션·인계 잠금·레지스트리 조회
    실패는 `launch-blocked` 다(fail-closed). caller 는 이 발사를 부른 세션(합격선 안
    이어가기의 현 세션 bg_id)이라 가드에서 뺀다 — 그 호출은 호출자 말고 산 세션이 있으면
    거절한다(인계는 호출자만 살아 있을 때 허용, spec 9.3). 예외는 이 이슈의 닫힌 인계 잠금이
    넘겨준 옛 세대가 쉬는 관제소 세션으로 되살아난 경우뿐이고, 그 세대는 정지를 확인한다(이슈 #1384). 가드를 통째로 우회하면(이슈 #841 전의 handoff-relay) 두 세션이 같은 워크트리를
    만진다. lease_kind 가 있고 caller 가 있으면 발사에 성공한 뒤 인계 잠금을 남긴다 — 옛
    세대(caller) 정리는 `sessguard.resolve_leases` 가 맡는다. 관제소가 띄운 세대면 120초
    뒤 정지를 보내고, 관제소 밖 세대(사람의 대화형 터미널 등)면 정지 없이 180초 뒤 알림만
    보낸다. 새 세대가 120초가 지나도 살아 있지 않으면 둘 다 하지 않고 잠금만 닫는다. caller 가
    비면 기다릴 옛 세대가 없으니 잠금도 없다.

    **조정 이슈(태그 `조정`)는 맨 앞에서 갈린다**(이슈 #841 spec 6절) — 사슬 백스톱·가드·
    프리플라이트·옵션 승계를 타지 않고 현재 조정자를 부른다(`_coord_launch`). 그 호출은
    `wait:decision` 을 떼지 않는다 — 일반 이슈는 새 세션이 뜨면 뗀다(`_mark_doing`).

    **조각(부모가 조정 이슈)은 사슬 백스톱만 건너뛴다**(이슈 #841) — 나머지 가드는 그대로
    타고, 발사문에는 조각 갈래가 실린다(`followup_block(fragment_of=)`)."""
    driver.pin_launch(conn, new_id)     # 상자가 시킨 발사면 표식부터 — 아래 어느 까닭으로 맡겨져도 나중의 발사가 읽는다(이슈 #20637)
    new_row = tracker.get(conn, new_id)
    # 팀 콘솔로 옮기는 중인 이슈는 어느 발사 길로도 띄우지 않는다(이슈 #1165 A8) — 조정 갈래보다도 앞이다.
    # 로그·알림은 남기지 않는다: 재개 루프가 tick 마다 다시 시도해도 태그를 뗄 때까지 같은 답이다.
    held = _migrate_hold_line(new_row)
    if held:
        return held
    if held := launchgate.block(conn, new_row, by=by):
        if launchgate.is_told(held):
            tell_pin(conn, new_id, held)
        return launchgate.held_line(held)
    if driver.required() and coord.is_coord(new_row):       # 조정자는 Claude 다. 살아 있으면 띄우지 않고 글을 넣으므로 여기서 막는다
        return launchgate.held_line("상자가 시킨 일로 이슈 조정자를 부르지 않는다")
    def wait_line(held):
        if acct_park:
            _park_acct(conn, new_id, held, {
                "by": by, "why": why, "last": _park_last(last), "auto_next": bool(auto_next),
                "use_preset": bool(use_preset), "skip_perms_override": skip_perms_override, "wake": acct_note,
                # 부른 세션·인계 잠금 종류도 남긴다 — 빠지면 재개가 그 세션을 가드에서 못 빼 `launch-blocked` 로 선다(최종 리뷰 I1)
                "caller": caller or "", "lease_kind": lease_kind or "",
                # 회차 성격(이슈 #20336) — 재개가 같은 갈래 설정으로 고르게
                "kind": kind or ROUND_NONE,
                # 사람이 보낸 코드 코멘트는 문을 안 지난다. 그때 서 있던 것을 적어 두고 그 뒤에 선 것만 본다(`queued_gone`)
                **({"stood": launchgate.standing(conn, new_row)} if by == "hand" else {})})
        return launchgate.held_line(held)
    if queued_press(conn, new_row):         # 줄에 선 누름은 고른 그대로 제 차례에 뜬다. 답과 코멘트는 이슈 기록에 있고 뜨는 세션이 읽는다
        return launchgate.held_line(launchgate.LINED)
    if held := launchgate.acct_block(conn, by, iid=new_id, caller=caller or ""):
        return wait_line(held)
    if coord.is_coord(new_row):
        # 사슬 백스톱보다 앞이다 — 백스톱은 트리 전체를 세서 조각이 11개면 조정 이슈의 결정
        # 재개까지 launch-skipped 가 된다. 가드보다도 앞이다 — 아니면 쉬는 조정자가 「쉬는
        # 관제소 세션」으로 정지된다.
        return _coord_launch(conn, new_id, new_row, last, why)
    # 조각이면 그 조정 이슈 번호(이슈 #841) — 발사문의 조각 갈래가 쓴다.
    fragment_of = coord.parent_coord(conn, new_id, new_row)
    # 조각은 폭주 백스톱을 건너뛴다 — `chain_of` 는 조정 이슈 뿌리부터 트리 전체를 세서 조각이
    # 11개면 12단이 되고, 그러면 조각 발사와 결정 재개가 전부 launch-skipped 가 된다. 조각은
    # `coord-launch` 가 auto_next=0 으로 띄워 서로를 잇지 않고(spec 11.5) 총량은 원장 40행
    # 상한이 묶는다(spec 11.1) — 사슬 길이로는 막지 않는다. 조정 이슈 밖 사슬은 종전대로다.
    # 직접 조각만 건너뛴다(일부러 비대칭) — 합격선 없는 후손은 issue-followup 으로 자식을 늘릴 수 있어 이 백스톱이 유일한 그물이다.
    # 미리 등록한 판(세션 전에 합격선이 박힌 판, 이슈 #1182)은 세지 않는다 — `_backstop_chain_len`.
    if not fragment_of:
        chain_len, prereg = _backstop_chain_len(conn, new_id)
        if chain_len >= MAX_AUTO_CHAIN:
            skipped = f"(미리 등록한 판 {prereg}개 빼고)" if prereg else ""
            return (f"launch-skipped: 사슬이 {chain_len}단{skipped} — 폭주 백스톱"
                    f"(MAX_AUTO_CHAIN={MAX_AUTO_CHAIN}), 발사는 관제소에서")
    # 발사 자리 거절은 아래 가드 **앞**이다 — 가드가 쉬는 세션을 멈추므로 뒤에서 거절하면 세션만 잃는다(이슈 #20028).
    # 아무것도 안 떴다는 확정이라 `launch-blocked` 다(`_spawn_ruled_out`). `run_claude` 의 `except` 로 흘리면 「세션은 떠 있을 수도 있다」고 거짓말한다. 알림은 재발사·프리플라이트 차단과 같은 자리
    # (`launch_blocked`) — 그 줄을 받은 `_spawn_notify` 는 다시 안 보낸다.
    # 「안 정함」 이슈(이슈 #20179 판 2): 사람 없는 길은 발사 자리가 저장소를 묻는 카드를 올리고 `asked` 를 세운다 — 그 카드 알림 하나만
    # 가게 거절 기록·`launch_blocked` 알림을 내지 않고 문에 막힌 줄(`launch-held`, 실패 아님)로 돌려준다. 사람이 보낸 코드 코멘트(`hand`)는
    # 카드 없이 「저장소를 먼저 고른다」로 아래 거절 갈래를 탄다.
    # 다른 PC 가 지금 못 받으면(이슈 #20676) 기다리면 풀리는 막힘이라 문에 막힌 것과 같이 표식도 알림도 없다 — 아래의 셋도 같다.
    try:
        launch_dir, pc = dispatch.launch_place(conn, new_id, kind="launch" if by == "hand" else "auto")
    except repos.NoLaunchRepo as e:
        if getattr(e, "asked", None):
            return f"{launchgate.HELD_HEAD} {e}"
        if isinstance(e, repos.FarUnready) and by != "hand":
            return launchgate.held_line(e.why)
        reason = str(e) or e.__class__.__name__
        try:
            tracker.add_log(conn, new_id, f"[발사 자리 거절] {reason[:200]}")
        except sqlite3.Error:
            pass
        try:
            notify.emit("launch_blocked",
                        f"⛔ 발사 자리 거절: #{new_id} {new_row['title']}",
                        body=reason[:300],
                        url=f"{OPS_SVC_BASE}/issues/{new_id}", prio=4,
                        issue_id=new_id, tags=["no_entry"],
                        dedup=f"launch_place_block:{new_id}:{tracker._now()[:10]}",
                        dedup_sent_only=True)
        except Exception:  # noqa: BLE001
            pass
        return f"launch-blocked: {reason[:160]} (까닭을 고친 뒤 발사는 관제소에서)"
    except Exception as e:  # noqa: BLE001 — 이 함수는 예외를 올리지 않는다(아래 run_claude 갈래와 같은 계약)
        return f"{_PLACE_UNREAD_HEAD} — {e}"
    pc_why = _spot_why(conn, new_id, pc)
    # 구동기의 거절도 같은 까닭으로 가드 앞이다(이슈 #20632) — 플러그인이 돌아오면 풀리는 막힘이다.
    # 기다리면 풀리는 것(쉬는 서버, 다 쓴 하루 금액)이면 API 자리와 같은 줄에 선다(이슈 #20731). 사람이 방금 보낸 것(`hand`)은 까닭으로 거절한다.
    if refused := driver.refusal(conn, new_id):
        if (by != "hand" or launchgate.turning()) and (why := driver.paused(conn, new_id)):
            driver_alert(refused, f"#{new_id} 의 자동 발사")
            return wait_line(why)
        return _driver_blocked(conn, new_id, refused)
    # 재발사 차단 — 이슈 #106 4항의 **자동 갈래**(독립 리뷰 I-5)를 #841 에서 「한 이슈에
    # 산 세션은 하나」로 넓혔다. 자동엔 볼 사람이 없으니 경고가 아니라 접는다. 실제
    # 위험은 push 재개다: `wait:push` 는 세션이 인계 등록 시점에 붙이는 태그라, 그
    # 세션이 아직 마무리 중일 때 push 가 오면 같은 이슈에 두 번째 세션이 사람 손 없이
    # 뜬다. `launch-blocked` 로 돌려주면 batch.resume_on_push 가 **태그를 유지**해 다음
    # 기회에 다시 시도한다(프리플라이트 차단과 같은 갈래). 판정의 정본은 CLI 레지스트리라
    # `claude agents` 조회에 안 흔들리고, 레지스트리를 못 읽으면 거절이다(옛 가드는 조회
    # 실패를 통과시켜 쉬는 세션 위로 둘째 세션이 떴다, #691).
    # 결과를 `why` 로 받지 않는다 — 이 함수의 인자 `why`(발사 사유)가 아래 반환 줄에
    # 쓰여, 덮으면 「launched · … ()」로 사유가 사라진다.
    mark = sessguard.launch_mark(conn, new_id)
    cleared, blocked_by = sessguard.clear_for_launch(conn, new_id, caller, **({"there": pc} if pc else {}))
    if not cleared and by != "hand" and launchgate.is_far(blocked_by):
        # 위의 문을 지난 뒤에 PC 가 끊겼다(이슈 #20676)
        return launchgate.held_line(blocked_by)
    if not cleared:
        try:
            tracker.add_log(conn, new_id, f"[재발사 차단] {blocked_by[:180]}")
        except sqlite3.Error:
            pass
        # 발사 차단 알림 셋(재발사·프리플라이트·발사 자리)은 이슈마다 하루 1건이다(이슈 #1231) — 재개 루프가
        # 태그를 유지한 채 tick 마다 다시 시도하므로, dedup 이 없으면 같은 막힘이 풀릴 때까지 폰이 되풀이 울린다.
        # 그 1건은 **폰에 닿은 것**이다(`dedup_sent_only`) — 개인 모드 기본은 게이트에 막힌 행도 「알렸다」로 쳐서,
        # 01:00 조용시간에 막힌 시도가 그날 아침 배너까지 먹는다. 원장엔 닿은 뒤의 것부터 `dedup` 으로 남는다.
        try:
            notify.emit("launch_blocked",
                        f"⛔ 재발사 차단: #{new_id} {new_row['title']}",
                        body=blocked_by[:200],
                        url=f"{OPS_SVC_BASE}/issues/{new_id}", prio=4,
                        issue_id=new_id, tags=["no_entry"],
                        dedup=f"relaunch_block:{new_id}:{tracker._now()[:10]}",
                        dedup_sent_only=True)
        except Exception:  # noqa: BLE001
            pass
        return f"launch-blocked: {blocked_by[:160]}" + ("" if launchgate.is_far(blocked_by) else " (발사는 관제소에서)")
    # 자동 발사도 프리플라이트를 탄다(이슈 #107 5항) — 사람이 볼 인터스티셜이
    # 없으니 실패면 발사를 접고 로그·폰 알림으로 넘긴다. 검사 자체의 실패는
    # 통과(수동 발사와 같은 판단).
    # 실패가 전부 로컬 주소(localhost·127.0.0.1) tcp 면 막지 않고 경고로 낮춘다(이슈 #1459) — 본문의
    # localhost URL 은 대개 다른 PC 를 설명하는 예시라(#1455 의 교육 PC 내장 Tomcat) 자동 경로에선 사슬이
    # 조용히 선다. 수동 발사 화면(`_preflight_page`)은 그대로 멈춘다 — 거기엔 사람이 보고 고를 자리가 있다.
    # 조수와 임시 조수(이슈 #20111), 일반 대화(이슈 #20544)는 본문을 두드리지 않는다 — 원장과 부탁 글에 적힌 주소는 사람이 물어본 것이지
    # 세션에 필요한 자원이 아니다.
    try:
        pf_results, pf_fail = ([], "") if secretary_ledger.is_any(new_row) or tracker.is_chat(new_row) else preflight.check_body(new_row["body"])
    except Exception:  # noqa: BLE001
        pf_results, pf_fail = [], ""
    wtail = ""
    if pf_fail and preflight.local_only(pf_results):
        wtail = f" · 프리플라이트 경고(로컬 주소, 발사는 진행): {pf_fail[:120]}"
        try:
            tracker.add_log(conn, new_id,
                            f"[프리플라이트 경고] {pf_fail[:200]} — 로컬 주소만 실패라 "
                            "자동 발사를 막지 않았다(이슈 #1459)")
        except sqlite3.Error:
            pass
        pf_fail = ""
    if pf_fail:
        try:
            tracker.add_log(conn, new_id,
                            f"[프리플라이트 차단] {pf_fail[:200]}")
        except sqlite3.Error:
            pass
        try:
            notify.emit("launch_blocked",
                        f"⛔ 프리플라이트 차단: #{new_id} {new_row['title']}",
                        body=pf_fail[:300],
                        url=f"{OPS_SVC_BASE}/issues/{new_id}", prio=4,
                        issue_id=new_id, tags=["no_entry"],
                        dedup=f"preflight_block:{new_id}:{tracker._now()[:10]}",
                        dedup_sent_only=True)
        except Exception:  # noqa: BLE001
            pass
        return (f"launch-blocked: 프리플라이트 실패 — {pf_fail[:160]} "
                "(자원 복구 후 발사는 관제소에서)")
    d = _round_settings(conn, new_row if use_preset else None)
    # last=None 은 큐 발사(이슈 #703)다 — 부모 세션이 없는 첫 발사.
    # 옵션은 /settings 의 launch.* 기본값으로 떨어진다.
    ctx = parse_ctx((last or {}).get("ctx_max"), default=d["launch.ctx_max"])
    # 모델·effort 는 판에 정한 값 → 갈래 값 → `last` → 설정 기본 순이다(이슈 #1400·#20336, `_launch_opts_from`). 자동
    # 발사 길은 전부 여기를 지나므로 판에 정한 값과 갈래 값의 적용 자리는 이 한 곳이다 — 길마다 덧대지 않는다.
    eff = _launch_opts_from(new_row if use_preset else None, last, d, kind)
    if use_preset:
        # 단계 상한(이슈 #20356) — 조정자 조각(`use_preset=False`)은 원장의 명시 선택이라 안 깎는다.
        eff = _stage_cap(conn, new_id, new_row, eff, d)
    model, effort = eff["model"], eff["effort"]
    if not _launch_ok("model", model, conn):
        model = d["launch.model"]       # 옛 행·오염 값 → 설정 기본
        # 이 줄이 없으면 `claude_run.build_argv` 의 model 허용목록(2026-09-12
        # 신설)이 여기서 ValueError 를 던지고, 아래 `except Exception` 이 그걸
        # `launch-failed: …` 문자열 하나로 접는다 — 후속 이슈는 등록되고 세션만
        # 안 뜬다. 사람이 안 보는 시각에 도는 경로라 그대로 묻힌다.
        # `handle_session_launch` 는 진작 둘 다 막고 있었다(독립 리뷰 I3).
        # `_launch_opts_from` 이 이미 목록으로 거르지만 이 마지막 그물은 발사 직전에 남긴다 — 고르는 규칙이
        # 바뀌어도 오염 값이 `build_argv` 에 닿지 않게.
    if not _launch_ok("effort", effort, conn):
        effort = d["launch.effort"]     # 옛 행('')·오염 값 → 설정 기본
    # 판에 정한 값이나 갈래 설정을 썼을 때만 발사 줄 끝에 붙는다 — 둘 다 아니면 줄은 종전 글자 그대로다.
    ptail = (f" ({eff['src']} {model}·{effort})"
             if eff["src"] in (PRESET_SRC, NEXT_SRC, RESUME_SRC) else "")
    if eff.get("capped"):
        ptail += f" ({_cap_text(eff)})"
    # skip_perms_override 가 None 이면 발사분 승계, 없으면 설정 기본(위 독스트링 skip_perms 문단).
    # None 이 아니면 그 값이 last 를 이긴다.
    if skip_perms_override is None:
        skip_perms = _inherited_skip_perms(last, d, conn)
    else:
        skip_perms = 1 if skip_perms_override else 0
    if perm_mode not in claude_run.PERM_MODES:
        perm_mode = ""                  # '-'·옛 값·오염 값 → 지정 안 함
    if perm_mode:
        skip_perms = 0                  # 상호 배타 — 핸들러와 같은 우선순위
    # 이름을 모듈(`import notify`)과 갈라 둔다 — 지역 `notify` 를 두면
    # 같은 함수의 `notify.emit(...)` 이 UnboundLocalError 로 죽는데,
    # 감싸고 있는 `except Exception: pass` 가 그걸 통째로 삼킨다
    # (2026-08-21 실측: 재발사 차단 알림이 조용히 사라졌다).
    # ctx_max·model·effort 와 같은 그룹(위 독스트링 "notify 는 다르다" 문단,
    # 최종 리뷰 I3) — 키가 없을 때만(last=None 또는 last={}) 설정으로
    # 떨어진다. `.get(key, default)` 를 쓴다 — `or` 가 아니다: notify 는
    # 0/1 뿐인 진짜 불리언이라 명시 0 도 유효한 값이고(모델·effort 의 빈
    # 문자열처럼 "값 없음"의 동의어가 아니다), 실제 세션 행은 키가 늘
    # 있으므로(스키마 기본값) 이 폴백은 큐 발사·발사분 없는 재개에서만
    # 발동한다.
    notify_flag = 1 if (last or {}).get("notify", d["launch.notify"]) else 0
    nxt = _next_open_pan(conn, new_id)
    # 사람이 고친 프롬프트는 통째로 사람 글이다 — `protect`(이슈 #1153).
    record_mode = _auto_mode(conn, new_row, by=by, kind=kind)
    mode = launchmode.with_perm(record_mode, perm_mode)
    began = tracker._now()      # 발사문을 짓기 앞이다 — 짓는 동안 온 답은 발사문에 없을 수 있다(`farwait.covered`)
    prompt = prompt_pieces.protect(prompt_override) or session_prompt(new_row, mode, **({"coming": True} if why == movedrow.CAME_WHY else {}))
    import pcmove       # 함수 안 — `session_prompt` 와 같다
    prompt = pcmove.note_at(new_row, prompt, pc)
    prompt += followup_block(
        new_id, ctx, bool(auto_next), next_pan=nxt["id"] if nxt else None,
        next_wait=_next_pan_wait(conn, nxt, new_id),
        perm_mode=perm_mode, scope=prompt_scope(new_row),
        # 꼬리는 합격선을 가리키기만 한다 — 고친 발사문에 구획이 없으면 전문을 싣는다(이슈 #1674).
        scope_above=has_scope(prompt),   # 표지 판정은 본문과 같은 잣대(이슈 #1676)
        # 판 밖 발사(이슈 #768) — new_row 는 이 함수 첫머리에서 다시 읽은
        # 행이라, handle_spawn_api 가 부르기 직전에 단 태그가 보인다.
        mode=_tail_mode(new_row, mode), spawned=_is_spawned(new_row), fragment_of=fragment_of, ledger=_ledger_block(new_row))
    prompt += _side_run_line(conn, new_id, _tail_mode(new_row, mode), model, pc)
    seq = f"i{new_id}x{len(tracker.sessions_for(conn, new_id)) + 1}"
    # 요청 없는 스레드(자동 이어발사·`wait:*` 재개)는 앞 세션을 시킨 사람을 이어받는다(팀 콘솔 P3) —
    # 발사 기록(`issue_session.user_id`)과 `work.requested_by` 가 같은 사람을 적는다. 개인 모드는 None.
    # 요청의 사람이 이미 있으면(사람이 누른 발사) 그 사람이 이긴다 — 앞 세션의 사람은 요청 사람이 없을 때만
    # 되는 대체값이다.
    prev_user = None if tracker.src_user_now() is not None else _row_user(last)
    # 이름은 발사 `try` 앞에서 짓는다 — DB 조회가 여기서 죽으면 아무것도 안 떴다(「떠 있을 수도」가 아니다).
    try:
        display = _session_display(conn, new_id, new_row["title"])
    except sqlite3.Error as e:
        return f"{_NAME_UNMADE_HEAD} — {e} (발사 안 함)"
    road = _road(pc, new_row, ctx_max=ctx, notify=notify_flag, auto_next=1 if auto_next else 0, mode=record_mode, by=by,
                 lease=lease_kind if caller else "", caller=caller, wake=acct_note, user=prev_user, pc_why=pc_why)
    try:
        # 표식을 다시 건다 — 문을 지난 뒤 사람이 구동기를 바꿔도 다른 구동기로 안 뜬다. 사람이 누른 띄우기는 표식을 안 본다. 줄에 섰다 뜨는
        # 것은 누른 때와 설정이 다를 수 있어 본다
        by_hand = by == "hand" and not launchgate.turning()
        with tracker.src_user_scope(prev_user), driver.requiring("" if by_hand else driver.pinned(new_row)):
            held, res = sessguard.launch_alone(conn, new_id, lambda: dispatch.run_claude(
                prompt, seq,
                cwd=launch_dir,
                model=None if model == "-" else model, once=False,
                display=display,
                effort=None if effort == "-" else effort,
                skip_perms=bool(skip_perms), perm_mode=perm_mode or None, issue_id=new_id, ctx_max=_cut_pct(new_row, ctx), **road),
                again=lambda: sessguard.check_start(conn, new_id, caller, there=pc), always=bool(road),
                mark=mark, skip=(caller,) if caller else ())
            if held:
                # 위의 가드를 지나 프리플라이트를 재는 사이 다른 프로세스가 띄웠거나 길이 닫혔다. 여기서부터 띄우기까지 이 이슈의 것은 하나다
                return launchgate.held_line(held) if by != "hand" else f"launch-blocked: {held[:160]}"
            name, rc, launch_out = res
    except Exception as e:  # noqa: BLE001 — 떴는지 알 수 없는 상태를 그대로 말한다
        if isinstance(e, errand.Unsure) and by != "hand":
            return launchgate.held_line(sessguard.unsure_why(pc or mirror.LOOP))
        return (f"launch-failed: {_launch_exc(e)} — 후속 이슈는 "
                "등록됐다, 세션은 떠 있을 수도 있다(시스템 탭 확인)")
    if isinstance(res, dispatch.PutOff) and by != "hand":
        return launchgate.held_line(res.why or sessguard.wait_why(pc))
    bg_id = claude_run.parse_bg_id(launch_out) if rc == 0 else ""
    if rc != 0 and driver.is_full(launch_out):          # 물은 뒤에 다른 띄우기가 마지막 자리를 잡았다
        return wait_line(_slot_why(launch_out))
    if rc != 0 and (by != "hand" or launchgate.turning()) and (why := driver.paused(conn, new_id)):      # 물은 뒤에 쉬기 시작했다
        return wait_line(why)
    if not bg_id:
        return (f"launch-failed: rc={rc} {(launch_out or '').strip()}"
                " — 후속 이슈는 등록됐다, 발사는 관제소에서")
    used, swap_note = dispatch.replaced(res)
    if used:      # 바꿔 띄웠으면 아래의 기록과 줄은 실제 값이다 — 고른 값으로 띄웠다는 꼬리는 뺀다
        model, effort = used.get("model", model), used.get("effort", effort) or "-"
        ptail = (f" ({swap_note})" if swap_note else "") + (f" ({_cap_text(eff)})" if eff.get("capped") else "")
    _record_mode(conn, new_id, record_mode)
    # 이슈 #130 3항 — 수동 발사와 같은 자리. auto=True 라 hold 는 안 덮는다.
    _mark_doing(conn, new_id, new_row, auto=True)
    try:
        tracker.add_session(conn, new_id, name, "" if pc else _resolve_sid(bg_id), bg_id, once=bool(road),
                            auto_next=1 if auto_next else 0, ctx_max=ctx,
                            model=model, effort=effort, skip_perms=skip_perms,
                            perm_mode=perm_mode, notify=notify_flag, auto=True,
                            user=prev_user, launch_by=by, pc=pc or sessguard.row_pc(bg=bg_id))
    except sqlite3.Error:
        _covered(conn, new_id, began, undo=True)
        return (f"launched · {bg_id} ({why} — 기록은 실패, "
                "/sessions?view=rounds 에서 확인해라. 재발사는 중복 세션을 만든다)")
    _covered(conn, new_id, began)
    keep_if_secretary(conn, new_id, new_row, bg_id)
    if not tracker.is_chat(new_row):
        plainchat.launched(conn, new_id)    # `_launch_core` 와 같은 까닭
    _adopt_parked(conn, new_id, bg_id)
    _log_pc(conn, new_id, pc, pc_why)
    _log_launch_rule(conn, new_id, kind, model, effort, eff, "" if swap_note else ptail, ctx)
    _log_swap(conn, new_id, swap_note)
    if lease_kind and caller:
        # 새 세대가 떴으니 옛 세대(caller)가 멎을 때까지 그 이슈의 다른 시작·깨움을
        # 막는다(spec 9.3). 옛 세대 정리는 `resolve_leases` 가 맡는다(관제소가 띄운 세대만 정지).
        # 기다릴 옛 세대가 없으면(caller 가 빔) 잠금이 지킬 것이 없어 남기지 않는다.
        try:
            sessguard.open_lease(conn, new_id, lease_kind, caller, bg_id)
        except sqlite3.Error:
            return (f"launched · {bg_id} ({why} — 인계 잠금 기록 실패, 옛 세대 "
                    f"정지는 손으로 확인해라){ptail}{wtail}")
        _await_seen(conn, new_id, pc, bg_id)    # 옛 세대 정지는 새 세대가 산 목록에 있어야 돈다(`if_alive`)
        wtail += _schedule_continue_stop(conn, new_id, lease_kind, caller, bg_id)
    else:
        _await_seen(conn, new_id, pc, bg_id)
    return f"launched · {bg_id} ({why}){ptail}{wtail}"


def _secretary_generation(conn, iid, bg) -> bool:
    """조수 이슈(이슈 #20111)에 묶인 관제소 세션인가 — 띄운 지 얼마나 됐든 본다. 소유 계보(`tracker.owned_bg_ids`)는 7일 창인데
    조수 한 세대는 그보다 오래 뜬다. 조수 이슈가 아니면 거짓이다. 잣대는 이슈 기록을 받는 세션과 같다(`sessionchat._forwardable`)."""
    return secretary_ledger.is_secretary(tracker.get(conn, iid)) and any(
        s["bg_id"] == bg and sessionchat._forwardable(conn, s, True) for s in tracker.sessions_for(conn, iid))


def _schedule_continue_stop(conn, iid, lease_kind, caller, new_bg) -> str:
    """이어달리기(`continue`)로 새 세대가 떴으면 옛 세대(caller) 정지를 바로 건다(이슈 #2117) — 반환 줄 꼬리, 안 걸면 ''.

    잠금 정리(`sessguard.resolve_leases`)만 기다리면 5분 점검(`tick.PERIOD_SEC`) 주기라 옛 세대가 턴을 끝내고도 2~8분
    목록에 떠 있었다(11-19~26 실측 130~463초). 여기서 넣는 `stop` 일은 콘솔 대기 일 고리(15초)가 돌며 새 세대가 살아
    있고(`if_alive`) 옛 세대가 턴을 끝냈을 때 멈추고, `STOP_DELAY_SEC` 까지 턴이 안 끝나면 조건 없이 멈춘다(`idle_by`) —
    상한은 잠금 정리가 정지를 보내는 나이(`sessguard.LEASE_STOP_S`)와 같아 옛 동작보다 늦게 멈추는 일은 없다. 관제소가
    띄운 옛 세대(`tracker.owned_bg_ids`)만이다 — 사람 터미널 세션은 잠금 정리처럼 멈추지 않는다(spec 9.2). 정지 일을
    못 넣어도 발사는 사실이고 잠금 정리가 그물로 남는다.

    그 이슈에서 살려 둠(`issue_session.keep`, `--keep-session`·기술지원 시작이 켠다)이 켜진 옛 세대에는 걸지 않는다 —
    인계 뒤에 켠 살려 둠은 `_keep_session` 이 대기 중인 이 일을 거두지만, 인계 전에 이미 켜져 있던 것은 여기서 봐야 한다.
    조수(이슈 #20111)는 살려 둠도 소유 계보의 7일 창도 안 본다(`schedule_prior_stop` 과 같은 까닭)."""
    if lease_kind != "continue" or not (caller in tracker.owned_bg_ids(conn) or _secretary_generation(conn, iid, caller)):
        return ""
    if not secretary_ledger.is_secretary(tracker.get(conn, iid)) and conn.execute(
            "SELECT 1 FROM issue_session WHERE issue_id=? AND bg_id=? AND keep=1", (iid, caller)).fetchone():
        return f" · 옛 세대 {caller} 는 살려 둠이 켜져 있어 정지를 걸지 않았다"
    try:
        wid = dispatch.schedule_stop(conn, caller, issue_id=iid, delay=0, if_alive=new_bg,
                                     idle_by=work._now(dispatch.STOP_DELAY_SEC))
    except (LookupError, sqlite3.Error) as e:
        return f" · 옛 세대 정지 예약 실패({_exc_line(e)}) — 5분 점검이 멈춘다"
    return f" · 옛 세대 {caller} 는 턴을 끝내면 곧 정지한다(관제소 일 #{wid})"


def schedule_prior_stop(conn, iid, new_bg) -> str:
    """호출자 없는 자동 발사(결정 답 재개)로 새 세대가 떴으면 이 이슈의 앞 세대 정지를 건다(이슈 #2419) — 줄, 안 걸면 ''.

    결정을 물은 세션은 `blocked:` 줄로 턴을 끝내 agents 목록에 Needs input 으로 서고, 프로세스가 사라져도 그 줄이
    남는다 — 산 세션만 보는 발사 가드(`sessguard.clear_for_launch`)는 그 줄을 못 보고, 정리 sweep 은 `done` 만 거둔다.
    인계 경로(`_schedule_continue_stop`)와 같은 정지 일이다 — 새 세대가 살아 있을 때만(`if_alive`), 턴을 끝냈을 때나
    `STOP_DELAY_SEC` 뒤에(`idle_by`) 멈춘다. 대상은 이 이슈에 묶인 관제소 발사분(`tracker.owned_bg_ids`) 가운데
    agents 목록에 아직 있는 것이고, 살려 둠(`keep`)이 켜진 세대는 건너뛴다. 목록을 못 읽거나 일을 못 넣어도 발사는
    사실이라 예외를 올리지 않고 줄로만 말한다.

    조수(이슈 #20111)는 세대마다 살려 둠이 켜져 있어, 건너뛰면 옛 세대를 아무도 안 멈춘다 — 살려 둠을 안 보고 조수의
    세대만 멈춘다. 세대는 이 이슈로 띄운 세션(`launch`)과 `handoff-relay` 가 이어 준 살려 둔 세션(`inherit`)이다. 이 이슈에
    붙기만 한 다른 이슈의 세션은 세대가 아니다. 7일 창보다 오래 뜬 세대도 센다(`_secretary_generation`)."""
    if not claude_run.is_bg_id(new_bg or ""):
        return ""
    try:
        rows = conn.execute("SELECT DISTINCT bg_id, MAX(keep) AS keep,"
                            " MAX(origin='launch' OR (origin='inherit' AND keep=1)) AS gen FROM issue_session"
                            " WHERE issue_id=? AND bg_id!='' AND bg_id!=? GROUP BY bg_id",
                            (iid, new_bg)).fetchall()
        owned = tracker.owned_bg_ids(conn)
        sec = secretary_ledger.is_secretary(tracker.get(conn, iid))
        if sec:
            owned |= {r["bg_id"] for r in rows if _secretary_generation(conn, iid, r["bg_id"])}
    except sqlite3.Error as e:
        return f" · 앞 세대 조회 실패({_exc_line(e)}) — 손으로 닫아라"
    prior = [(r["bg_id"], r["keep"] and not sec) for r in rows if r["bg_id"] in owned and (r["gen"] or not sec)]
    if not prior:
        return ""
    try:
        listed = {a.get("id") for a in dispatch.agents()}
    except Exception as e:                                  # noqa: BLE001 — 목록 실패가 발사를 실패로 만들지 않는다
        return f" · agents 목록을 못 읽어 앞 세대 정지를 걸지 않았다({_exc_line(e)})"
    parts = []
    for bg, keep in prior:
        if bg not in listed:
            continue
        if keep:
            parts.append(f"앞 세대 {bg} 는 살려 둠이라 정지를 걸지 않았다")
            continue
        try:
            wid = dispatch.schedule_stop(conn, bg, issue_id=iid, delay=0, if_alive=new_bg,
                                         idle_by=work._now(dispatch.STOP_DELAY_SEC))
        except (LookupError, sqlite3.Error) as e:
            parts.append(f"앞 세대 {bg} 정지 예약 실패({_exc_line(e)})")
            continue
        parts.append(f"앞 세대 {bg} 는 곧 정지한다(관제소 일 #{wid})")
    return "".join(f" · {p}" for p in parts)


def launch_preset_fields(model, effort):
    """CLI·API 가 실어 온 판 발사 옵션 → (`tracker.update` 칸 사전, 거절 사유). 빈 값은 안 건드림(칸을 안
    싣는다), `-` 는 지우기(`''`), 그 밖은 실린 구동기의 목록(`driver.model_ok`·`effort_ok`) 안이어야 한다(이슈 #1400).
    목록 밖이면 칸 사전은 비고 사유 한 줄이다 — 저장 전에 거른다(`tracker.update` 게이트가 최종선)."""
    fields = {}
    for key, val, ok, names in (("model", model, driver.model_ok, driver.model_names),
                                ("effort", effort, driver.effort_ok, driver.effort_names)):
        val = (val or "").strip()
        if not val:
            continue
        if val == "-":
            val = ""
        elif not ok(val):
            return {}, (f"발사 옵션 {key} 는 {'·'.join(names())} 중 하나다(지우기는 -): {val}")
        fields[f"launch_{key}"] = val
    return fields, ""


def _preset_note(row):
    """안내 줄 꼬리(이슈 #1400) — 판에 정한 값이 있으면 ` · 발사 옵션 opus·high(판에 정함)`, 없으면 ''. 닫기의
    `next:` 줄과 인계의 `wait:merge`/`wait:push` 줄이 쓴다 — 그 판이 나중에 무엇으로 뜰지 지금 말한다."""
    label = tracker.launch_preset_label(row)
    return f" · 발사 옵션 {label}(판에 정함)" if label else ""


# 판에 정한 발사 옵션(이슈 #1400)의 출처 이름 셋 — `effective_launch_opts` 의 `src` 이자 발사 줄 꼬리의 머리다.
PRESET_SRC = "판에 정한 값"
LAUNCHED_SRC = "발사분"
SETTINGS_SRC = "설정 기본"

# 칸 출처가 여럿이면 `src` 는 이 차례에서 가장 앞인 것이다.
_SRC_RANK = (PRESET_SRC, NEXT_SRC, RESUME_SRC, SPAWN_SRC, LAUNCHED_SRC, SETTINGS_SRC)


def _launch_opts_from(row, last, d, kind=ROUND_NONE):
    """`effective_launch_opts` 의 알맹이 — 이미 읽은 이슈 행·설정을 받는다(`_auto_launch` 가 다시 안 읽게).

    칸(모델·effort)마다 따로 고른다: ① 판에 정한 값(비지 않고 목록 안) ② 갈래 값 — 회차 성격 `kind` 의 설정 칸
    (`ROUND_KEYS`, 이슈 #20336). 「물려받기」(`defaults.INHERIT`)거나 목록 밖이면 건너뛴다 ③ `last` 의 값(목록 안)
    ④ 설정 기본(`launch.model`·`launch.effort`). 성격이 없으면(`ROUND_NONE`) ② 가 없어 이 기능 전과 글자 그대로
    같은 값을 돌려준다. 조정 이슈는 ①② 를 안 본다 — 그 발사는 조정자 호출(`_coord_launch`)이라 값이 쓰이지 않는다.
    목록 밖 값을 걸러야 하는 이유: `claude_run.build_argv` 가 ValueError 를 던지면 `_auto_launch` 가 그걸
    `launch-failed` 한 줄로 접어 사람이 안 보는 시각의 발사가 그대로 묻힌다.

    `src` 는 칸 출처 가운데 가장 앞인 것이다(판에 정한 값 > 갈래 설정 > 발사분 > 설정 기본). 성격이 있으면 칸별 출처
    `srcs = {"model", "effort"}` 도 싣는다(발사 로그 한 줄이 쓴다) — 성격 없는 호출의 dict 는 종전 꼴 그대로다."""
    last = last or {}
    coord_row = coord.is_coord(row)
    row = {} if coord_row else (row or {})
    rkeys = {} if coord_row else ROUND_KEYS.get(kind, {})
    out, srcs = {}, {}
    for key in ("model", "effort"):
        preset = row.get(f"launch_{key}") or ""
        rule = d.get(rkeys[key], defaults.INHERIT) if key in rkeys else defaults.INHERIT
        prev = last.get(key) or ""
        if preset and _launch_ok(key, preset):
            out[key], srcs[key] = preset, PRESET_SRC
        elif rule != defaults.INHERIT and _launch_ok(key, rule):
            out[key], srcs[key] = rule, ROUND_SRC[kind]
        elif _launch_ok(key, prev):
            out[key], srcs[key] = prev, LAUNCHED_SRC
        else:
            out[key], srcs[key] = d[f"launch.{key}"], SETTINGS_SRC
    out["src"] = min(srcs.values(), key=_SRC_RANK.index)
    if kind in ROUND_LABEL:
        out["srcs"] = srcs
    return out


def effective_launch_opts(conn, iid, last, kind=ROUND_NONE):
    """자동 발사가 쓸 모델·effort 와 그 출처 — `{"model", "effort", "src"}`(이슈 #1400), 성격이 있으면 `srcs` 도.

    `src` 는 사람이 읽는 출처다 — 한 칸이라도 판에 정한 값이면 「판에 정한 값」, 아니면 갈래 설정에서 한 칸이라도
    왔으면 「이어 회차 설정」·「재개 회차 설정」(이슈 #20336), 아니면 `last` 에서 왔으면 「발사분」, 아니면 「설정 기본」.
    `last` 는 `_auto_launch` 에 넘기는 그 행이다(이 이슈 발사분·조상 발사분·`None`), `kind` 는 그 발사의 회차 성격이다."""
    row, d = tracker.get(conn, iid), driver.launch_settings(conn)
    return _stage_cap(conn, iid, row, _launch_opts_from(row, last, d, kind), d)


def _round_settings(conn, row):
    """자동 발사가 이 행에 쓸 설정 — `driver.launch_settings` 다. 모델이 구동기를 정하는 관제소의 일반 대화는 앞 회차가 없을 때의 모델이 「대화
    모델」(`chat.model`)이다: 사람이 띄우는 것(`plainchat._opts`)과 같은 구동기로 뜬다."""
    d = driver.launch_settings(conn)
    if row and tracker.is_chat(row) and driver.by_model(conn) and (model := plainchat.setting_value(conn, "chat.model")):
        d["launch.model"] = model
    return d


def auto_model(conn, row, last=None, kind=ROUND_NONE):
    """자동 발사가 이 행을 `last`·`kind` 로 띄울 때의 모델(`_launch_opts_from`) — 발사 앞에서 구동기를 묻는 자리가 `driver.pick` 에 준다.
    승인 대기열은 `last` 가 없다(`launch_ready_now`). 조정 이슈는 조정자의 것이다(`_coord_launch`)."""
    row = dict(row) if row is not None else None
    d = _round_settings(conn, row)
    if coord.is_coord(row):
        model = (last or {}).get("model") or ""
        return model if driver.model_ok(model) else coord.default_model(d["launch.model"], conn)
    return _launch_opts_from(row, last, d, kind)["model"]


def spawn_model(conn, row):
    """바로 띄우기(`_spawn_fire`)가 이 행을 띄울 모델."""
    return auto_model(conn, row, None, ROUND_ASKED if _is_asked(row) else ROUND_SPAWN)


def wake_kind(conn, iid):
    """다시 깨우는 회차의 성격(이슈 #20336) — 세션 기록이 하나도 없으면(새 이슈에 건 날짜 예약) 첫 회차라 성격이 없다. 승인 대기열 첫 발사와
    같은 까닭이다(설계 3절)."""
    return ROUND_RESUME if tracker.sessions_for(conn, iid) else ROUND_NONE


def next_model(conn, iid, kind=ROUND_NONE):
    """이 이슈를 지금 다시 띄우면 쓸 모델 — 줄에 세울 때 고른 것, 판에 정한 값, 앞 발사분, 설정 차례다(`manual_launch_opts` 와 같다). 조수는 제 발사
    옵션이다. 일반 대화를 새 세션으로 시작하는 자리(`plainchat._start`)는 앞 발사분을 안 보니 제 모델을 준다. 어느 길로 뜨는지 모르는 물음(`driver.pick(iid=)`)이 쓰고, 길을 아는 자리는 `auto_model` 이나 고른 값을 준다."""
    import batch     # 함수 안 — `manual_launch_opts` 와 같다
    row = tracker.get(conn, iid)
    if row and secretary_ledger.is_secretary(row):
        import secretary
        return secretary.LAUNCH_OPTS["model"]
    if row and (press := queued_press(conn, row)):
        return press["opts"]["model"]
    return auto_model(conn, row, batch._decision_resume_opts(conn, iid)[0], kind)


# 단계 상한(이슈 #20356, 설계 `specs/2026-12-12-launch-model-rules-design.md` 8절) — 이 단계에 선 이슈의 자동 발사는 effort 를
# `launch.impl_effort_cap` 밑으로 깎는다. 낱말은 `issuestage` 의 것이다(「구현 n/N판」은 기록에 「구현」으로 남는다).
CAP_STAGES = ("구현", "머지", "내보내기", issuestage.USABLE)
CAP_SRC = "단계 상한"


def _cap_text(eff):
    """발사 줄·로그 꼬리 — 「단계 상한으로 max→high」."""
    was, now = eff["capped"]
    return f"{CAP_SRC}으로 {was}→{now}"


def _issue_stage(conn, iid):
    """이슈의 지금 단계 낱말 — 단계 기록(`stagelog.current`, 콘솔 일꾼이 한두 분 간격으로 적는다). 기록이 없거나 못 읽으면 ""."""
    try:
        import stagelog
        return (stagelog.current(conn, [iid]).get(iid) or {}).get("stage") or ""
    except sqlite3.Error:
        return ""


def _has_ledger(row):
    """판 장부가 있나 — 계획이 승인돼 판을 이슈 본문에 옮긴 뒤다(`issue-milestone`). 「안 함」 판만 남은 장부는 없는 것으로 본다."""
    body = (row or {}).get("body") or ""
    if pan_ledger.BEGIN not in body:
        return False
    return any(p.state != "안 함" for p in (pan_ledger.parse_ledger(body) or ()))


def _stage_cap(conn, iid, row, eff, d):
    """자동 발사의 effort 를 단계 상한으로 깎는다(이슈 #20356). 깎으면 새 dict 에 `capped=(전, 후)` 를 싣고 effort 출처를
    `CAP_SRC` 로 바꾼다 — 안 깎으면 받은 dict 그대로다.

    안 깎는 경우: 상한이 `-`(목록 밖), 고른 effort 가 단계가 없는 값(`-` CLI 기본), 상한 이하, 판에 정한 effort(이 이슈에 사람이
    직접 박은 값이 이긴다 — 설계 8.3), 조정 이슈, 단계가 `CAP_STAGES` 밖(설계·시작 전·단계 모름·끝남·기록 없음). 단 「설계」라도
    판 장부가 있으면 깎는다 — 계획이 승인돼 첫 구현 회차가 코드를 커밋하기 전이다(결정 20356.1)."""
    levels = driver.get(driver.CLAUDE).models().efforts     # 상한 설정은 Claude 의 단계 차례다
    cap, effort = d.get("launch.impl_effort_cap", "-"), eff.get("effort")
    if cap not in levels or effort not in levels or levels.index(effort) <= levels.index(cap):
        return eff
    row = row or {}
    if coord.is_coord(row) or (row.get("launch_effort") or "") in levels:
        return eff
    stage = _issue_stage(conn, iid)
    if stage not in CAP_STAGES and not (stage == "설계" and _has_ledger(row)):
        return eff
    out = dict(eff, effort=cap, capped=(effort, cap))
    if "srcs" in eff:
        out["srcs"] = dict(eff["srcs"], effort=CAP_SRC)
    return out


# 한 번 누름 옵션 줄의 출처 글(이슈 #1487 「한 번 누름 계약」 표 아래) — 넷 가운데 하나다.
MANUAL_SRC_SETTINGS = "설정 기본값"
MANUAL_SRC_QUEUED = "줄에 세울 때 고른 것"


def _hm(stamp):
    """`2026-10-31T09:28:00`(또는 공백 구분) → `10-31 09:28`. 꼴이 다르면 받은 글 그대로."""
    stamp = stamp or ""
    if len(stamp) >= 16 and stamp[4] == "-" and stamp[10] in "T ":
        return f"{stamp[5:10]} {stamp[11:16]}"
    return stamp


def manual_launch_opts(conn, iid, row=None, *, auto=False, carry=False):
    """사람이 한 번 눌러 띄울 때 쓸 옵션과 그 출처(이슈 #1487 결정 3·18·20).

    `{model, effort, ctx_max, notify, skip_perms, perm_mode, mode, record_mode, src_text, round, preset}`. 칸마다 사슬을 탄다 —
    모델·effort 는 판에 정한 값 → 발사분 → 설정(`_launch_opts_from`, 자동 길과 같다), 컨텍스트·폰 알림·권한 확인
    생략은 발사분 → 설정, 권한 모드는 설정뿐이다. 방향은 이슈에 적힌 것 → 설정이고, 멈추는 방향으로 이미 떴던 이슈는
    설정으로 돌아간다(`launchmode.manual`, 이슈 #20611). 발사분은 이 이슈의 마지막 `origin='launch'` 행, 없으면 가까운
    조상의 발사 행이다(`batch._decision_resume_opts` — 붙인·이어받은 행은 옵션 칸이 비어 건너뛴다). 권한 확인 생략이
    처음 발사에서 설정을 보는 것만 자동 길과 다르다(사람이 그 글을 보고 누른다). 값은 `handle_session_launch` 가 그대로
    받는 꼴이다 — `perm_mode` 는 `""`(지정 안 함) 또는 `plan`, 권한 모드가 있으면 권한 확인 생략은 0 이고 plan 이면
    방향이 `design` 으로 내려간다(`launchmode.with_perm`, 핸들러와 같은 규칙). `record_mode` 는 내리기 전 방향이고, 이슈에 적히는
    것과 발사 폼이 싣는 것이 이 값이다(이슈 #20611).

    `src_text` 는 옵션 줄에 적을 출처다: 「설정 기본값」, 「모델·effort 는 판에 정함, 나머지는 <발사분 글 또는
    설정 기본값>」, 「이 이슈 발사분(N회차, MM-DD HH:MM)」(N 은 그 행이 이 이슈 세션 행 가운데 몇째인지), 「조상 #N
    발사분」. `round` 는 이번에 띄우면 몇 회차인지다(이 이슈 세션 행 수 + 1 — 발사 라벨 `i<id>x<회차>` 와 같은 셈).
    `preset` 은 모델·effort 가 판에 정한 값에서 왔는지다(세션 화면 「다시 띄우기」가 `[발사 옵션]` 로그 한 줄을 가른다).
    API 자리를 기다리는 줄에 사람이 세운 이슈면(`queued_press`) 그때 고른 칸이 모두 이긴다. 줄이 띄울 것과 화면이 말하는 것이 같다.

    auto: 관제소가 그날 띄울 때의 값(`_auto_launch`, 이슈 #20018 예약 창) — 자동 길은 설정의 권한 모드를 안 보고, 방향은 예약
    깨우기(`batch._wake_same_issue`)와 같은 차례다(`launchmode.auto`, 처음 뜨는 회차의 설정 칸은 안 본다).
    carry: 같은 일을 잇는 띄우기(새 세션으로 넘어가기, 세션 목록의 다시 띄우기) — 방향은 적힌 그대로다(`launchmode.carried`)."""
    import batch     # 지연 import — batch 가 issues 를 함수 안에서 부른다(순환 없음)
    if row is None:
        row = tracker.get(conn, iid)
    d = driver.launch_settings(conn)
    last, last_src = batch._decision_resume_opts(conn, iid)
    last = last or {}
    eff = _launch_opts_from(row, last, d)
    model = eff["model"] if _launch_ok("model", eff["model"], conn) else d["launch.model"]
    effort = eff["effort"] if _launch_ok("effort", eff["effort"], conn) else d["launch.effort"]
    if last:
        ctx_max = parse_ctx(last.get("ctx_max"), default=d["launch.ctx_max"])
        skip_perms = 1 if last.get("skip_perms") else 0
    else:
        ctx_max = d["launch.ctx_max"]
        skip_perms = 1 if d["launch.skip_perms"] else 0
    notify_flag = 1 if last.get("notify", d["launch.notify"]) else 0
    perm_mode = d["launch.perm_mode"] if d["launch.perm_mode"] in claude_run.PERM_MODES and not auto else ""
    if perm_mode:
        skip_perms = 0
    sessions = tracker.sessions_for(conn, iid)
    if not launchmode.takes_mode(row):
        mode = "do" if auto else launchmode.setting(conn)       # 방향이 없는 이슈 — 발사문이 이 값을 안 본다
    elif auto:
        mode = launchmode.auto(conn, row)
    elif carry:
        mode = launchmode.carried(conn, row)
    else:
        mode = launchmode.manual(conn, row, sessions=len(sessions))
    last_text = ""
    if last:
        if int(last.get("issue_id") or 0) == int(iid):
            ids = [s["id"] for s in reversed(sessions)]     # 오래된 것부터 — 회차 순
            n = ids.index(last["id"]) + 1 if last.get("id") in ids else len(ids)
            last_text = f"이 이슈 발사분({n}회차, {_hm(last.get('created'))})"
        else:
            last_text = last_src or LAUNCHED_SRC
    if eff["src"] == PRESET_SRC:
        src_text = f"모델·effort 는 판에 정함, 나머지는 {last_text or MANUAL_SRC_SETTINGS}"
    else:
        src_text = last_text or MANUAL_SRC_SETTINGS
    out = {"model": model, "effort": effort, "ctx_max": ctx_max, "notify": notify_flag,
           "skip_perms": skip_perms, "perm_mode": perm_mode,
           "mode": launchmode.with_perm(mode, perm_mode), "record_mode": mode, "takes_mode": launchmode.takes_mode(row),
           "src_text": src_text, "round": len(sessions) + 1, "preset": eff["src"] == PRESET_SRC}
    press = None if auto else queued_press(conn, row)
    if press and _launch_ok("model", press["opts"]["model"], conn):
        out.update({k: v for k, v in press["opts"].items() if k in out}, src_text=MANUAL_SRC_QUEUED, preset=False)
    return out


def _log_preset_launch(conn, iid, ptail):
    """판에 정한 값으로 띄웠으면 그 이슈 로그에 한 줄 — 발사 줄은 부른 쪽 응답에만 남아 이슈 화면에서는
    조상 값 대신 무엇으로 떴는지가 안 보인다. 실패는 삼킨다(세션은 이미 떴다)."""
    if not ptail:
        return
    try:
        tracker.add_log(conn, iid, f"[발사 옵션]{ptail} — 조상·이 이슈 발사분 대신 이 판에 정한 값으로 띄웠다")
    except sqlite3.Error:
        pass


def _log_swap(conn, iid, note):
    """고른 모델·effort 를 바꿔 띄운 발사(`dispatch.replaced`)의 이슈 로그 한 줄. 실패는 삼킨다(세션은 이미 떴다)."""
    if not note:
        return
    try:
        tracker.add_log(conn, iid, f"[발사 옵션] {note}")
    except sqlite3.Error:
        pass


def _log_launch_rule(conn, iid, kind, model, effort, eff, ptail, ctx=None):
    """자동 발사가 무엇으로 떴는지 이슈 로그에 한 줄(이슈 #20336 설계 5절). 성격이 있으면 갈래 칸이 「물려받기」여도
    `[발사 옵션] <모델>·<effort> — <성격> · 모델 <출처>, effort <출처>` 를 남긴다 — 갈래를 낮추기 전후를 같은 꼴로
    세어 비교한다(`[발사 옵션]%회차 ·%`). 바로 띄우기 둘은 컨텍스트 상한도 갈려 `ctx` 를 덧붙인다(이슈 #20432). 성격이 없으면 종전대로 판에 정한 값을 쓴 발사만 남긴다(`_log_preset_launch`).
    실패는 삼킨다(세션은 이미 떴다)."""
    if kind not in ROUND_LABEL:
        if eff.get("capped") and eff["src"] != PRESET_SRC:
            try:      # 성격 없는 자동 발사도 깎았으면 한 줄(이슈 #20356) — 판에 정한 모델이면 아래 줄이 꼬리를 싣는다
                tracker.add_log(conn, iid, f"[발사 옵션] {model}·{effort} — {_cap_text(eff)}")
            except sqlite3.Error:
                pass
            return
        _log_preset_launch(conn, iid, ptail)
        return
    # 설정 기본은 설정 화면의 카드 이름으로 적는다 — 로그만 읽고 고칠 자리를 찾게(이슈 #20432)
    srcs = {k: "「세션 발사 기본값」" if v == SETTINGS_SRC else v for k, v in (eff.get("srcs") or {}).items()}
    tail = f" · 컨텍스트 {ctx}%" if ctx and kind in (ROUND_SPAWN, ROUND_ASKED) else ""
    tail += f" · {_cap_text(eff)}" if eff.get("capped") else ""
    try:
        tracker.add_log(conn, iid, f"[발사 옵션] {model}·{effort} — {ROUND_LABEL[kind]} · "
                                   f"모델 {srcs.get('model', eff['src'])}, effort {srcs.get('effort', eff['src'])}{tail}")
    except sqlite3.Error:
        pass


def _exc_line(e):
    """예외 → 「이름: 내용」. 내용이 빈 예외(`TimeoutError()`)는 이름만 — 무엇이 났는지는 말한다."""
    return f"{e.__class__.__name__}: {e}" if str(e) else e.__class__.__name__


def _coord_launch(conn, iid, row, last, why, text=""):
    """`_auto_launch` 의 조정 이슈 갈래(이슈 #841 spec 6절) — 현재 조정자를 부르고
    `coord.call` 의 줄을 그대로 돌려준다(성공이면 `launched` 로 시작한다). 조정자는 이 이슈
    하나의 세션이 아니라서 가드·프리플라이트·발사 옵션 승계를 타지 않는다. `last` 의
    model·effort 는 새 조정자를 띄울 때만 쓰인다. 성공이면 진행으로 옮긴다(hold 는 안 덮는다).
    `why` 가 호출 글의 「누가」이고, `text` 는 사람 말이다 — 자동 발사는 비워 「사용자 말 아님」
    머리만 보내고, /code 코멘트 발사(`console._launch_for_comment`)는 그 코멘트 글을 싣는다.

    **콘솔 밖에서는 콘솔에 부탁한다**(`coord.IN_CONSOLE`) — batch.service·머지 워커도 이 함수를
    부르는 별도 프로세스인데, 깨우기 자리(`sessionchat._claim_wake`)가 콘솔 메모리라 거기서
    깨우면 같은 세션에 `--resume` 이 둘 나갈 수 있다(#746). `coord.call_via_console` 이 콘솔의
    `POST /api/coord/call` 로 콘솔 안에서 부르고 그 줄을 받는다(못 닿으면 `launch-failed` — 재개
    호출자는 대기 표식을 남기고 다음 기회에 다시 부른다). 진행 전이는 콘솔이 아니라 여기서 한다.
    그 길은 사람 말을 싣지 않는다 — 콘솔 밖 호출자는 `_auto_launch` 뿐이라 글이 늘 비어 있다.
    글이 왔으면 버리고 부르는 대신 실패 줄로 거절한다.

    **결정 재개 표식(`wait:decision`)은 떼지 않는다** — 조정자 호출 경로에서 그 표식을 떼는 것은
    결정 재개(`batch.resume_on_decision`)가 부르기 전에 하는 선점뿐이다(실패하면 되단다). 조정자는 이 이슈의
    새 세션이 아니라 상주 세션이라, 불렀다고 결정 답을 읽은 것이 아니다. 여기서 떼면 계획 승인
    결정이 열린 동안의 자동 재개·/code 호출이 표식을 지워 사람이 나중에 답해도 결정 재개가 표식
    없음으로 접히고, 결정 재개 중에도 멈춘 조정자를 깨우는 동안(~20초) 깨어난 조정자가 다음
    결정에 막 단 표식을 지운다.

    예외를 올리지 않는다(`_auto_launch` 의 계약) — `coord.call` 은 글을 넣거나 띄운 뒤의 tracker
    쓰기에서 sqlite 오류를 올릴 수 있다."""
    if text and not coord.IN_CONSOLE:
        return ("launch-failed: 이슈 조정자 호출 실패 — 콘솔 밖에서는 사람 말을 실어 부르지 "
                "않는다(콘솔에서 다시 보내라)")
    model = (last or {}).get("model") or ""
    effort = (last or {}).get("effort") or ""
    try:
        if coord.IN_CONSOLE:
            ok, line = coord.call(conn, iid, who=why, text=text, model=model, effort=effort)
        else:
            ok, line = coord.call_via_console(conn, iid, who=why, model=model, effort=effort)
    except Exception as e:  # noqa: BLE001 — 부른 쪽은 줄만 본다
        return f"launch-failed: 이슈 조정자 호출 실패 — {_exc_line(e)}"
    if ok:
        _mark_doing(conn, iid, row, auto=True, keep_decision_mark=True)
    return line


def handle_coord_call_api(iid, who, model="", effort=""):
    """POST /api/coord/call — 콘솔 밖 프로세스(batch.service·머지 워커)의 조정 이슈 호출을 콘솔
    안에서 돌린다(이슈 #841, `coord.call_via_console` 의 짝). (HTTP 코드, {"ok", "msg"}).

    `coord.call` 이 답했으면 거절·실패 줄이어도 200 이고 그 줄을 그대로 싣는다 — 부른 쪽이 그 줄을
    자기 결과로 쓴다(재개 호출자가 접두로 성공을 가른다). 진행 전이(`_mark_doing`)는 하지 않는다 —
    부른 프로세스의 `_coord_launch` 몫이다. 예외는 `_coord_launch` 와 같은 줄로 접어 500 이다."""
    raw = str(iid or "")
    if not raw.isdecimal():
        return 400, {"ok": False, "msg": "launch-failed: 조정 이슈 번호가 숫자가 아니다"}
    try:
        conn = tracker.connect()
        try:
            ok, line = coord.call(conn, int(raw), who=(who or "").strip()[:80] or "자동 호출",
                                  model=model or "", effort=effort or "")
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 글을 넣거나 띄운 뒤의 기록 실패일 수 있다
        return 500, {"ok": False, "msg": f"launch-failed: 이슈 조정자 호출 실패 — {_exc_line(e)}"}
    return 200, {"ok": bool(ok), "msg": line}


def handle_coord_launch_api(frag, caller):
    """POST /api/coord/launch — 조각 이슈 하나를 원장으로 판정해 띄운다(이슈 #841 spec 11.5, CLI
    `bin/coord-launch`). (HTTP 코드, {"ok", "msg"}). 판정 일곱 단계 가운데 1~4단계는
    `coord.launch_gate`(이슈 상태 `open`과 보관 중 아님·위임대기 표식 없음·원장 상태·모델·합격선·의존), 5단계가 산 세션 가드,
    6단계가 발사, 7단계가 기록이다.

    `caller` 는 호출 세션 id8(`X-Watchdog-Session`, 사람 터미널이면 빈 값)이다 — 현재 조정자(칸의 bg)나
    사람만 띄운다. 칸이 비었는데 세션이 부르면 그 세션은 조정자가 아니다. 거절은 전부 아무것도 안 띄운다:
    403(부른 쪽) · 409(판정·가드·발사 거절의 줄) · 500(저장소 오류).

    5단계는 `check_start` 하나로 끝낸다 — 쉬는 세션도 멈추고 띄우지 않는다(`_auto_launch` 의 자동 발사
    가드는 쉬는 관제소 세션을 정지하고 통과시킨다). 「대기」 조각에 산 세션이 있는 것 자체가 원장과 어긋난
    상태라 사람이나 조정자가 봐야 한다.

    6단계: 원장의 model·effort 로 `_auto_launch` 를 부른다 — `skip_perms=1`·`notify=1`·`auto_next=0`(조각은
    서로를 잇지 않는다), 방향은 자동 차례(`_auto_mode`)다. 조각은 사슬 백스톱을 건너뛰고 발사문에 조각 꼬리를 싣는다(`_auto_launch`).
    성공 줄은 `launched` 로 시작한다. 그 밖(`launch-held`·`launch-blocked`·`launch-failed`·`launch-skipped`)은 줄을 그대로
    409 로 싣는다. 계정 여유에 막힌 줄만 꼬리를 「다시 불러라」로 바꾼다 — 맡기지 않으니(`acct_park=False`) 「관제소가 띄운다」는
    거짓이다(이슈 #20259 최종 리뷰 I2).

    7단계: 띄웠으면 조정 이슈와 조각 이슈에 `[조정] 조각 #N 발사(model·effort)` 를 남긴다. 세션은 이미 떴으니 이
    기록의 실패는 500 이 아니다(조정자가 안 떴다고 읽고 다시 부르면 안 된다) — 줄 끝에 말만 붙인다."""
    try:
        conn = tracker.connect()
        try:
            slot = tracker.coord_slot(conn)
            if caller and (slot is None or caller != slot["bg_id"]):
                return 403, {"ok": False, "msg": "현재 이슈 조정 세션이나 사람만 조정 하위 이슈를 띄운다"}
            ok, why, model, effort = coord.launch_gate(conn, frag)
            if not ok:
                return 409, {"ok": False, "msg": why}
            cid = coord.parent_coord(conn, frag)      # 판정이 본 부모 — 7단계 기록이 그 이슈에 간다
            with driver.choosing(int(frag), model or "-"):
                v = sessguard.check_start(conn, frag, there=None)
            if not v.ok:
                return 409, {"ok": False, "msg": v.reason}
            # 원장의 model·effort 가 이긴다(`use_preset=False`, 이슈 #1400 결정) — 조정자가 조각마다 적은 발사
            # 시점의 명시 선택이다. 판에 정한 값을 태우면 아래 7단계 로그 「발사(model·effort)」가 거짓이 된다.
            line = _auto_launch(conn, frag, {"model": model, "effort": effort,
                                             "skip_perms": 1, "notify": 1},
                                auto_next=False, why="조정 발사", use_preset=False, by="own",
                                acct_park=False)
            if launchgate.is_acct(held := launchgate.held_why(line)):
                # 맡기지 않았으니 「관제소가 띄운다」가 아니다 — 다시 띄울 쪽은 조정자다(이슈 #20259 최종 리뷰 I2)
                line = launchgate.held_line(held, requeued=False)
            if not line.startswith("launched"):
                return 409, {"ok": False, "msg": line}
            note = f"{coord.CALL_LOG_TAG} 하위 이슈 #{frag} 발사({model}·{effort})"
            try:
                for iid in (cid, frag):
                    tracker.add_log(conn, iid, note)
            except sqlite3.Error as e:
                line += f" — 로그 기록 실패({e})"
            return 200, {"ok": True, "msg": line}
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {"ok": False, "msg": f"저장소 오류: {e}"}


def _not_ready_reason(conn, row):
    """대기열(`tracker.launch_queue`)에 없는 까닭 한 줄 — 칩이 정하는 것은 칩 사유,
    그 밖은 SQL 이 거른 까닭이다."""
    if row["state"] != "open":
        return f"상태 {row['state']}"
    if row["owner"] != "claude":
        return "승인 전"
    iid = row["id"]
    chip, reason = tracker.triage_chip(
        row, tracker.open_decisions_map(conn, [iid]).get(iid, []),
        tracker.open_blockers_map(conn, [iid]).get(iid, []))
    if chip != "ready":
        return tracker.CHIP_LABEL[chip] + (f"({reason})" if reason else "")
    if why := driver.pin_refusal(conn, row, lambda: auto_model(conn, row)) or launchgate.far(conn, iid):
        return why
    return "보관 중이거나 조정 하위 이슈다"


# 승인 대기열 발사가 실패해 사람에게 넘긴 줄 — 이슈 상세의 까닭 줄(`next_view._mark_reason`)이 이 꼴로 「사람이 띄울 판」 표식을
# 누가 달았는지 가른다.
LAUNCH_READY_FAIL_HEAD, LAUNCH_READY_FAIL_TAIL = "[발사 실패]", " — 사람 차례"


def launch_ready_now(conn, iid, why, *, live=None, human=False):
    """승인된 이슈 한 건의 발사를 지금 시도한다(이슈 #914 spec 4.3). 한 줄을 돌려준다.

    부르는 자리는 둘이다 — 관리인 `launch`(실행 모드, `steward.act`)와 tick 의 `batch.fill_launch_queue`. 판단은
    관리인과 사람이 이미 했다 — 여기는 기계적 시도 한 번이다.

    1. `launch.queue_cap` 이 0 이면 안 띄운다. 동시 상한은 처리량 단계를 탄 값이다(`pace.cap`, 이슈 #20511) — 사람 손
       (`human=True`, 지금 부르는 곳 없음)은 기준값 밑으로 안 내려가고 높음은 받는다. 단계가 상한을 기준보다 줄여 막으면 대기 줄이 「대기 — 처리량 단계 낮음(동시 2)」 꼴이다.
    2. 대기열 조건(열림·담당 클로드·칩 🟢·보관·조각 아님)을 못 채우면 그 까닭으로
       「대기」다. 선행 미완료·결정 남음이 여기서 걸린다.
    3. 살아 있는 클로드 세션 수를 모르면(`claude agents` 조회 실패) 「대기 — 살아 있는 세션 수를
       모른다」 — 안 띄우고 아무것도 안 바꾼다(조회가 돌아오면 다음 호출이 센다).
       센 수가 있으면 상한 − 세션 수가 0 이하일 때 「대기 — 자리 없음」.
    4. 대기열에서 이 이슈보다 앞선 🟢 가 빈 자리를 다 차지하면 「대기 — 순번」 —
       즉시 시도가 대기열 순서(`_QUEUE_ORDER`)를 새치기하지 않는다.
    5. **선점한다**(최종 리뷰 I-1). 조정 이슈가 아니면 `_auto_launch` 바로 앞에서 그 이슈를
       조건부로 진행에 올린다 — `tracker.update(state="doing", expect={"state": "open",
       "owner": "claude"})`. 조건이 어긋나면(그새 다른 호출이 잡았거나 사람이 담당·상태를
       바꿨다) 행은 `updated` 까지 그대로이고 「대기 — 그새 다른 발사가 잡았거나 담당·상태가
       바뀌었다」다. 이 줄은 `launch-` 로 시작하지 않아 tick 이 거기서 멈추지 않는다.
       선점이 없으면 같은 이슈가 둘 뜬다: `_auto_launch` 는 ssh 발사(길면 20초쯤)가 돌아온
       뒤에야 진행 전이와 세션 기록을 남기고, 가드(`sessguard.clear_for_launch`)는 세션
       기록으로 판정한다. 그래서 첫 발사가 도는 동안 이슈는 여전히 열림·담당 클로드·🟢 이고,
       tick·판정 칸 두 번 누름·관리인이 그 이슈를 또 띄웠다(세 갈래 모두 재현). 선점은
       `update` 의 진행 전이를 그대로 탄다(첫 착수 시각 COALESCE 등). 성공한 발사의 `_mark_doing` 은 이미 진행인 이슈라 상태를
       안 건드리고 대기 표식만 뗀다.
       **조정 이슈는 선점하지 않는다.** `_coord_launch` 는 세션을 직접 띄우지 않는다. 중복은
       콘솔의 `coord.call` 이 잠금(`_LOCK`)과 「방금 띄웠다·깨우는 중」 `launch-blocked` 로
       거른다. 선점하면 아래 7 의 일시 줄마다 진행을 열림으로 되돌려야 한다. 조정 이슈 갈래는
       선점이 생기기 전과 같다.
    6. 통과하면 옛 하루 1회 큐 발사와 같은 무인 발사다. `last=None` 은 부모 세션이
       없는 큐 발사, `auto_next=False` 는 박제값일 뿐 게이트가 아니다(이슈 #1481 — 이 세션이
       넘기면 다음 세션은 이 값과 상관없이 뜬다), `skip_perms_override=True` 는
       사람 없는 세션이 권한 프롬프트 앞에 서지 않게 하는 것이다.
    7. `launched` 가 아니면(`launch-failed`·`launch-blocked`·`launch-skipped`) 「사람이 띄울 판」
       표식(`tracker.NO_LAUNCH_TAG`)을 달고, 선점한 이슈를 진행에서 열림으로 되돌리고,
       `[발사 실패] <줄> — 사람 차례` 를 남긴다(계획 P1, 이슈 #20018 — 보류는 사람만 세운다).
       **표식이 먼저다** — 거꾸로면 열림·표식 없음인 틈에 다른 tick 이 같은 이슈를 집는다. 되돌림은
       조건부라 그새 사람이 바꾼 상태는 안 덮는다. 이 쓰기들의 예외는 아래 예외 계약을 탄다. 셋 다 문구가 「발사는
       관제소에서」이고, `launch-blocked` 는 나올 때마다 차단 알림을 낸다 — 표식이
       없으면 tick 이 10분마다 같은 알림을 쌓는다. 사람이 띄우면 표식은 떨어진다. **조정 이슈의 일시 결과는 예외다** —
       `_auto_launch` 가 조정 이슈를 `_coord_launch` 로 일찍 돌려보내 그 알림 자리를 안
       탄다. `coord.retry_later` 가 말하는 줄(방금 띄웠다·깨우는 중·인계 중의
       `launch-blocked`, 콘솔에 못 물어봄 — tick 은 콘솔 밖이라 조정자를 콘솔 경유로
       부른다)은 알림 없이 다음 호출이 다시 시도하는 몫이라, 표식도 로그도 없이 줄만
       돌려주고 다음 tick 이 다시 시도한다. 조정 이슈의 그 밖의 실패(소켓·못 깨웠다·
       콘솔이 낸 예외)는 일반 이슈처럼 표식을 단다.

    8. 문에 막힌 줄(`launch-held`, 이슈 #20018)은 실패가 아니다 — 고른 뒤에 막는 것이 생겼다(그새 예약을
       걸었다). 선점만 열림으로 되돌리고 표식도 로그도 없이 「대기 — <까닭>」을 돌려준다. 다음 tick 은 칩이
       그 이슈를 안 고른다.

    선점의 부수효과: 발사가 실패해 표식을 단 이슈도, 예외로 끝나 열림으로 되돌린 이슈도
    `started_at`(첫 착수 시각)이 이 시도 시각으로 박힌다. 선점이 진행 전이라서이고, COALESCE
    라 나중의 진짜 착수가 그 값을 덮지 않는다.

    `live` 는 살아 있는 클로드 세션 수를 이미 센 호출자(tick)가 넘긴다 — 건마다
    `claude agents` 를 다시 묻지 않으려는 것이다. 조회가 성공해 센 수여야 하고(tick 은
    조회가 실패하면 이 함수를 안 부른다), 안 넘기면 여기서 센다.

    **예외 계약**: 예외(`_auto_launch` 의 sqlite 예외 등)는 삼키지 않고 호출자에게 올린다.
    세 호출자는 저마다 감싸되 줄은 한 도우미(`launch_exception_line`)로 만든다. 선점 뒤의 예외는
    두 자리에서 난다. `_auto_launch` 자신과, 위 7 의 쓰기(`add_issue_tag`·`update`·`add_log`)다(재리뷰 2 I-1).
    어느 쪽이든 올리기 전에 선점을 푼다(`_unclaim_if_no_new_session`, 최종 리뷰 FR6). 실패한 시도의
    열린 트랜잭션을 되돌리고, 이번 시도 전후로 이슈의 세션 행(`issue_session`) 수가 늘지
    않았으면 진행을 열림으로 조건부 되돌린다(`expect={"state": "doing", "owner": "claude"}`,
    그새 남이 바꾼 것은 안 덮는다). 표식을 달기 전에 죽었으면 이슈는
    대기열에 남아 다음 tick 이 다시 띄우고, 표식이 커밋된 뒤면 사람이 띄울 판으로 남는다. 선점이 생기기 전의 자가 치유와 같다. `_auto_launch`
    의 현실의 예외는 세션을 띄우기 전에 난다. 가드가 쓰는 `[정지 후 발사]` 로그가 잠금에 걸리는
    경우가 그렇다. 띄운 뒤의 단계(`_mark_doing`, `add_session`, `_resolve_sid`)는 예외를 올리지
    않는다. 행 수가 늘었으면 세션이 뜬 것이라 진행으로 둔다.
    풀지 않는 경우가 하나 있다. 위 7 의 쓰기가 죽었는데 그 실패 줄이 세션이 떴을 수도 있다고
    말하면(`_spawn_ruled_out` 가 아니라고 한다 — `launch-failed: rc=0` 과 `run_claude` 예외 줄, 최종
    리뷰 FR11) 진행으로 둔다. 되돌리면 다음 tick 이 같은 이슈를 또 띄우는데 중복이 미실행보다 비싸다.
    도우미의 줄이 세션을 확인하라고 말한다.
    남는 중복 위험은 둘이다. 세션이 떴는데 그 행 쓰기가 sqlite 밖의 예외(프로그래밍 오류)로
    죽으면 행이 없어 되돌리고, 다음 tick 이 같은 이슈를 또 띄운다. 0 아닌 rc 인데 실제로는 세션이
    떴으면(수동 발사·배치도 안 떴다고 읽는 경우다) 표식 쓰기까지 죽었을 때 같은 일이 난다.
    되돌림 단계의 sqlite 오류는 삼킨다. 그때 이슈는 진행으로 남고 도우미의 줄이 세션을
    확인하라고 말한다. 되돌려도 `started_at` 은 선점이 박은 시도 시각 그대로다(위
    부수효과)."""
    base = defaults.get(conn, "launch.queue_cap")
    if base <= 0:
        return "대기 — 자동 발사 꺼짐(동시 상한 0)"
    lv = pace.level(conn)
    cap = pace.cap(conn, "queue", base, human=human, lv=lv)     # 사람 손은 기준값 밑으로 안 내려가고 높음은 받는다(설계 3.1)
    shrunk = f"대기 — 처리량 단계 {pace.NAMES[lv]}(동시 {cap})"        # 단계가 기준보다 줄여 막을 때의 줄(D8)
    if cap <= 0:
        return shrunk
    row = tracker.get(conn, iid)
    if row is None:
        return "대기 — 없는 이슈"
    if human and driver.pin_refusal(conn, row, lambda: auto_model(conn, row)) and tracker.unpin_driver(conn, iid):     # 사람이 이 이슈를 지금 구동기에 맡겼다
        tracker.add_log(conn, iid, "[구동기 표식 뗌] 사람이 이 이슈를 맡겼다 — 지금 설정과 모델의 구동기로 뜬다")
    rows = tracker.launch_queue(conn, limit=None)
    queue = [r["id"] for r in rows]
    if iid not in queue:
        return "대기 — " + _not_ready_reason(conn, row)
    if live is None:
        live = _live_claude_active_count(conn)
        if live is None:
            return "대기 — " + live_unknown()
    room = cap - live
    if room <= 0:
        return shrunk if cap < base else "대기 — 자리 없음"
    pos = queue.index(iid)
    if pos >= room and driver.by_model(conn):       # 앞줄이 계정 여유나 구동기에 막혀 못 뜨는 것이면 자리를 안 쓴다 — 다른 구동기로 갈 뒤의 것이 뜬다
        ahead = [r for r in rows[:pos] if not driver.refusal(conn, model=auto_model(conn, r) or "-")]
        pos = len(launchgate.split(conn, "queue", ahead))
    if pos >= room:
        return f"대기 — 순번 {pos + 1}"
    # 선점(위 5) — 조정 이슈는 빼고, 발사 바로 앞에서 open→doing 을 조건부로 쓴다.
    claim = not coord.is_coord(row)
    if claim:
        rows_before = len(tracker.sessions_for(conn, iid))   # 예외 뒤 되돌림의 잣대(예외 계약)
        if not tracker.update(conn, iid, state="doing",
                              expect={"state": "open", "owner": "claude"}):
            return "대기 — 그새 다른 발사가 잡았거나 담당·상태가 바뀌었다"
    line = ""
    try:
        line = _auto_launch(conn, iid, None, auto_next=False, why=why,
                            skip_perms_override=True, by="queue", acct_park=False)
        held = launchgate.held_why(line)
        if held is not None:
            if claim:
                tracker.update(conn, iid, state="open", expect={"state": "doing", "owner": "claude"})
            return f"대기 — {held}"
        if not line.startswith("launched"):
            if coord.is_coord(row) and coord.retry_later(line):
                return line
            tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)      # 되돌리기보다 먼저다(위 7)
            if claim:
                tracker.update(conn, iid, state="open", expect={"state": "doing", "owner": "claude"})
            tracker.add_log(conn, iid, f"{LAUNCH_READY_FAIL_HEAD} {line}{LAUNCH_READY_FAIL_TAIL}")
    except Exception:
        # 실패 줄이 세션이 떴을 수도 있다고 말하면 되돌리지 않는다(예외 계약).
        if claim and (not line or _spawn_ruled_out(line)):
            _unclaim_if_no_new_session(conn, iid, rows_before)
        raise                      # 원래 예외 그대로 — 줄은 호출자가 도우미로 만든다
    return line


# `launch-failed` 가운데 `dispatch.run_claude` 앞에서 진 줄의 머리 — rc 가 없어도 아무것도 안 떴다(`_spawn_ruled_out`)
_PLACE_UNREAD_HEAD = "launch-failed: 발사 자리를 못 읽었다"
_NAME_UNMADE_HEAD = "launch-failed: 세션 이름을 못 지었다"


def _spawn_ruled_out(line):
    """`_auto_launch` 의 비발사 줄이 이번 시도가 세션을 띄우지 않았다고 확정하나(`launch_ready_now` 의 예외
    계약, 최종 리뷰 FR11). 표식 쓰기가 죽었을 때 선점을 열림으로 되돌려도 되는지의 잣대다.

    - `launch-held`·`launch-skipped`·`launch-blocked` — 문·사슬 백스톱·가드·프리플라이트가 `dispatch.run_claude` 앞에서
      돌려준 줄이다.
    - 발사 자리를 못 읽었거나 세션 이름을 못 지은 `launch-failed`(`_PLACE_UNREAD_HEAD`·`_NAME_UNMADE_HEAD`) — 역시 `run_claude` 앞이다.
    - `launch-failed: rc=N`(N 이 0 아님) — ssh·wrapper 가 실패를 돌려줬다. 수동 발사의 「발사 실패」와 배치
      `_launch` 가 rc 실패를 다루는 방식과 같다.

    그 밖은 떴을 수도 있다. `launch-failed: rc=0 …` 은 id 를 못 읽은 것이고(`claude_run.parse_bg_id` — 떴는지
    알 수 없다), 그 밖의 rc 없는 `launch-failed` 는 `run_claude` 가 예외로 끝난 것이다(ssh 20초 타임아웃 등 — 그 줄이
    「세션은 떠 있을 수도 있다」고 말한다). 모르는 줄도 여기다. 되돌리면 다음 tick 이 같은 이슈를 또 띄우는데,
    중복이 미실행보다 비싸다(`batch._launch` 의 ssh 타임아웃 주석)."""
    if line.startswith((launchgate.HELD_HEAD, "launch-skipped", "launch-blocked", _PLACE_UNREAD_HEAD, _NAME_UNMADE_HEAD)):
        return True
    return line.startswith("launch-failed: rc=") and not line.startswith("launch-failed: rc=0 ")


def _unclaim_if_no_new_session(conn, iid, rows_before):
    """선점 뒤 시도(`_auto_launch` 나 비발사 줄 뒤 표식·되돌림 쓰기)가 예외로 끝났을 때 선점을 푼다(`launch_ready_now` 의
    예외 계약, 최종 리뷰 FR6).

    실패한 시도의 열린 트랜잭션을 먼저 되돌린다. 조건부 쓰기(`update(expect=)`)는 열린 트랜잭션 안에서
    ValueError 라 순서가 이렇다. 그다음 이 이슈의 세션 행 수가 선점 전(`rows_before`)보다 늘지 않았으면
    진행을 열림으로 되돌린다. 「행이 있나」로 재지 않는 것은 옛 회차의 행이 있는 이슈도 되돌려야 해서다.
    조건(진행·담당 클로드)이 어긋나면 그새 남이 바꾼 것이라 그대로 둔다.

    이 단계의 sqlite 오류는 삼킨다. 호출자는 원래 예외를 받아야 하고, 되돌리지 못한 이슈는 진행으로 남아
    예외 줄(`launch_exception_line`)이 세션을 확인하라고 말한다. 연결에 열린 트랜잭션을 남기지 않는다.
    tick 은 같은 연결로 다음 이슈를 선점한다."""
    try:
        if conn.in_transaction:
            conn.rollback()
        if len(tracker.sessions_for(conn, iid)) <= rows_before:
            tracker.update(conn, iid, state="open",
                           expect={"state": "doing", "owner": "claude"})
    except sqlite3.Error:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass


# 발사 시도가 예외로 끝났을 때의 줄머리 — 판정 칸·관리인 승인·tick 이 같은 글을 남긴다.
LAUNCH_EXC_HEAD = "[발사 시도 예외]"


def launch_exception_line(conn, iid, e):
    """`launch_ready_now` 가 예외로 끝났을 때 두 호출자(관리인
    `steward._do_launch`·tick `batch.fill_launch_queue`)가 쓰는 한 줄 — `[발사 시도 예외] <예외> —
    <지금 상태 문장>`. 이슈 로그에 남기고(sqlite 오류는 삼킨다) 같은 줄을 돌려준다. 호출자는 그 줄을
    응답·요약에 싣는다.

    문장은 고정 문구가 아니라 이슈를 **다시 읽은** 상태에서 만든다(최종 리뷰 FR5). 선점 뒤에 난
    예외는 `launch_ready_now` 가 대개 열림으로 되돌려 놓지만(FR6), 세션 행이 생겼거나, 세션이 떴을
    수도 있는 실패 줄 뒤 상태 쓰기(`update`)가 죽었거나(FR11), 되돌리지 못했으면 이슈는 진행이다. 그때 옛 고정
    문구 「대기열에 남아 tick 이 다시 띄운다」는 거짓이다.

    - 진행인데 세션 기록(`issue_session`)이 없다 — 세션이 떴을 수도 있어 일부러 진행으로 두었거나
      (FR11), 선점을 되돌리지 못했다(되돌림 단계의 sqlite 오류). 어느 쪽이든 세션이 떴는지 모른다.
      시스템 탭에서 확인하라고, 다시 띄우면 중복이 될 수 있다고 말한다.
    - 열림·담당 클로드 — 대기열에 남아 tick 이 다시 띄운다. 「사람이 띄울 판」 표식이 섰으면(표식을 단 뒤 로그만 죽었다)
      대기열이 안 집으므로 사람에게 띄우라고 말한다.
    - 그 밖 — 지금 상태와 담당(세션 기록이 있으면 그 수까지)을 있는 그대로 적는다.

    읽기 전에 실패한 시도가 남긴 반쪽 쓰기(열린 트랜잭션)를 되돌린다. 세 호출자 모두 시도 전에 제
    쓰기를 커밋하므로 열린 트랜잭션은 실패한 시도의 것뿐이고, 다른 프로세스가 보는 사실은 커밋된
    것이다. 로그를 못 써도 되돌린다 — tick 은 같은 연결로 다음 이슈를 선점하는데, 선점
    (`tracker.update(expect=)`)은 열린 트랜잭션 안에서는 ValueError 다."""
    try:
        if conn.in_transaction:
            conn.rollback()
        row = tracker.get(conn, iid)
        recorded = len(tracker.sessions_for(conn, iid)) if row else 0
    except sqlite3.Error as e2:
        state = f"지금 상태를 못 읽었다({_exc_line(e2)}) — 이슈 화면에서 확인해라"
    else:
        if row is None:
            state = "이슈가 없다"
        elif row["state"] == "doing" and not recorded:
            state = ("진행으로 잡혔다 — 세션이 떴는지 시스템 탭에서 확인해라"
                     "(다시 띄우면 중복이 될 수 있다)")
        elif row["state"] == "open" and row["owner"] == "claude":
            state = ("사람이 띄울 판으로 남겼다 — 관제소에서 띄워라"
                     if tracker.NO_LAUNCH_TAG in (row["tags"] or "").split(",")
                     else "대기열에 남아 tick 이 다시 띄운다")
        else:
            state = (f"지금 상태 {row['state']} · 담당 {row['owner'] or '빈칸'}"
                     + (f" · 세션 기록 {recorded}건" if recorded else ""))
    # 예외 글은 자른다 — 이슈 로그는 다음 발사문의 로그 창에 실린다(`[재발사 차단]`·`[프리플라이트 차단]` 과 같은 상한).
    line = f"{LAUNCH_EXC_HEAD} {_exc_line(e)[:200]} — {state}"
    try:
        tracker.add_log(conn, iid, line)
    except sqlite3.Error:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
    return line


# ── 판 밖 발견 즉시 발사(이슈 #768) ──────────────────────────────────────
# 세션이 동시 진행 가능한 판 밖 S 건을 `bin/issue-new --now` 로 등록하면
# 여기 게이트를 거쳐 곧바로 뜬다(spec `specs/2026-09-25-spawn-now-design.md`).
# 승인 대기열 발사(`launch_ready_now`)와 같은 급의 무인 발사 경로라 나란히 둔다.


def _spawn_opts(conn, asked=False):
    """바로 띄우기(`issue-new --now`)의 고정 발사 옵션 — `_auto_launch` 의 `last` 자리에 넣는다
    (spec §6.2-4). 부모 세션에게서 물려받지 않는다 — 부모 행을 넘기면 부모 옵션(예: 컨텍스트 25%)으로 뜬다.
    모델·effort 는 싣지 않는다: 회차 성격(`ROUND_SPAWN`·`ROUND_ASKED`)이 설정 칸을 고른다(`_launch_opts_from`).
    컨텍스트 상한은 사람이 바란 일(`asked`, 이슈 #20432)이면 일반 기본값, 세션이 찾은 것이면 제 칸이다. notify 는
    늘 켠다: 사람이 화면에서 안 누르고 뜨는 세션이라 막히면 사람이 알아야 한다."""
    d = defaults.load(conn, "launch")
    return {"ctx_max": d["launch.ctx_max"] if asked else d["launch.spawn_ctx_max"], "notify": 1}


def _spawn_cap(conn, human=False):
    """바로 띄우기 동시 상한 — 설정 「바로 띄우기 동시 상한」(기본 2)을 처리량 단계로 늘이고 줄인 값(이슈 #20511, `pace.cap`).
    사람이 바란 일(`human` — 조수가 부탁받아 바로 띄운 일)은 기준값 밑으로 안 내려가고 높음은 받는다(설계 3.1). 사람이 바란 일도 함께 센다 —
    이 상한은 누가 바랐나가 아니라 기계에 동시에 도는 세션 수를 막는 것이다(이슈 #20432)."""
    return pace.cap(conn, "spawn", human=human)


def _spawn_rows(conn):
    """바로 띄우기 표식(`SPAWN_TAGS`)이 붙은 done 아닌 이슈(id 순) — 동시 상한의 후보 집합."""
    hit = " OR ".join(["instr(',' || tags || ',', ',' || ? || ',') > 0"] * len(SPAWN_TAGS))
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM issue_task WHERE state<>'done' AND ({hit}) ORDER BY id", SPAWN_TAGS)]


def _spawn_live_count(conn, agents):
    """살아 있는 세션이 붙은 판 밖 발사 수(spec §6.2-3).

    세는 방식은 `_live_claude_active_count` 와 같다(죽은 세션이 남긴 doing 은 세지 않는다).
    **조회 실패는 다르다** — 그쪽은 이슈 #914 부터 None(모름)을 돌려줘 호출자가 안 띄우지만,
    여기는 agents 조회 실패(None)를 `live_sessions_of` 가 빈 목록으로 접어 0 이 된다(fail-open).
    못 미더우면 띄우고, 반경은 상한 몇 개다. fail-closed 로 바꾸면 조회가 흔들리는 날
    판 밖 발사가 통째로 멈춘다."""
    return sum(1 for r in _spawn_rows(conn)
               if live_sessions_of(conn, r["id"], agents))


def _spawn_origin(conn, sid):
    """판 밖 발견처 이슈 id(spec §6.4) — 그 세션이 발사된(`origin='launch'`)
    이슈 중 가장 최근 것, 발사 행이 없으면 가장 최근에 붙은 이슈, 하나도
    없으면(대화 세션·사람 터미널) None. 「최근」은 행 id 로 잰다 — 한 세션의
    행은 `created` 가 같아 순서를 못 가른다(`tracker.issues_of_session`)."""
    if not sid:
        return None
    rows = tracker.issues_of_session(conn, sid)
    pick = [r for r in rows if r["origin"] == "launch"] or rows
    return max(pick, key=lambda r: r["id"])["issue_id"] if pick else None


def _spawned_session(conn, sid):
    """이 세션이 판 밖 발사로 뜬 세션인가(spec §6.2-2 재귀 금지).

    발견처(`_spawn_origin`)와 달리 **붙은 행 전부**의 이슈를 본다 — 막는 쪽은
    넓게 본다. 판 밖 발사가 판 밖 발사를 부르는 연쇄는 동시 상한으로는 총량이
    안 막힌다."""
    if not sid:
        return False
    for r in tracker.issues_of_session(conn, sid):
        row = tracker.get(conn, r["issue_id"])
        if row is not None and _is_spawned(row):
            return True
    return False


def _spawn_target_error(conn, row, sid):
    """대상 게이트(spec §6.2-1) — 어긋나면 이유 한 줄, 맞으면 ''.

    이 문으로 아무 번호나 띄워 #703 사람 판정을 건너뛰는 길을 막는다. 방금
    등록한 열린 S 이슈이고, 세션이 한 번도 안 붙었고, 등록한 세션이 부른
    것(`src_session` = 호출 세션, 둘 다 비면 사람 터미널)만 통과한다.
    조각(부모가 조정 이슈)은 다른 문을 다 통과해도 거절한다 — 조각은 `coord-launch`
    로만 띄운다(이슈 #841, 원장 상태·의존·합격선 판정을 비켜 가면 안 된다).

    호출 세션이 비면(사람 터미널) 추가로 이 이슈의 출처를 본다(접면 리뷰
    F9) — `src_session` 비교만으로는 웹 폼·배치 등 **어떤 경로로 만들었든**
    등록·호출 세션이 둘 다 비면 통과한다. 사람 터미널 호출은 `issue-new`
    CLI 가 등록한 이슈(`src_kind='cli'`·`src_detail='issue-new'`, `_new`
    테스트 헬퍼가 `tracker.set_src("cli", "issue-new", sid)` 로 심는 값과
    같다)만 믿는다. 시간 창은 안 둔다 — 창은 언젠가는 깨진다(컨트롤러
    룰링, "no freshness window").

    담당(owner)이 이미 있으면 거절한다(최종 리뷰 FR-M2) — `--now` 는 "사람이
    정할 것이 없다"(spec §4 ③)는 세션의 판단을 전제하는데, owner 가 이미
    있다는 것은 누군가 이미 그 판단을 했다는 뜻이다(CLI `now_error` 가
    `--owner` 와 같이 못 쓰게 막는 것과 같은 이유 — `/settings` 기본 owner
    가 `me` 인 사용자는 이 경로를 못 쓰지만, `me` 는 애초에 사람이 한다는
    뜻이라 일관적이다). 부수 효과로 `batch.slot_waiters`(컨트롤러 룰링
    F1a — owner 없는 것만 재개)가 걱정하던 "영원히 대기"도 여기서 먼저
    막힌다."""
    iid = row["id"]
    if row["state"] != "open":
        return f"열린 이슈가 아니다(#{iid} {row['state']})"
    # 조각(부모가 조정 이슈)은 `coord-launch` 로만 띄운다(이슈 #841 spec 8) — 판 밖 발사는 원장 상태·
    # 의존·합격선 판정을 안 거치므로 이 문으로 조각을 부르면 그 판정을 비켜 간다. 만들기 요청에서는
    # `PARENT_NOW_REASON` 이 같은 길을 막았고, 이미 있는 조각을 가리키는 호출은 여기서 막는다.
    if coord.parent_coord(conn, iid, row):
        return (f"조정 하위 이슈는 coord-launch 로 띄운다(#{iid}) — 판 밖 발사는 원장·의존 "
                "판정을 못 거친다")
    if row["size"] != "S":
        return (f"S 크기가 아니다(#{iid} {row['size'] or '미정'}) — "
                "판 밖 발사는 S 만 띄운다")
    if tracker.sessions_for(conn, iid):
        return f"이미 세션이 붙은 이슈다(#{iid}) — 판 밖 발사는 첫 발사만 한다"
    if row["owner"]:
        return (f"담당이 정해진 이슈다(#{iid} {row['owner']}) — 판 밖 발사는 "
                "판정 전 이슈만 띄운다")
    if (row["src_session"] or "") != (sid or ""):
        return (f"등록한 세션의 호출이 아니다(#{iid}) — 바로 띄우기는 "
                "등록한 세션만 부른다")
    if not sid and not (row["src_kind"] == "cli"
                        and row["src_detail"] == "issue-new"):
        return f"사람 터미널 호출은 issue-new 로 등록한 이슈만 띄운다(#{iid})"
    return ""


_SPAWN_FAILED = ("launch-blocked", "launch-failed", "launch-skipped")


def _spawn_record(conn, row, line):
    """결과 한 줄을 두 이슈 로그에 남기고 발견처 id(없으면 None)를 준다
    (spec §6.4·§7-3). 발사가 실패한 줄은 `[판 밖 발사 실패]` 로 머리를 가른다.

    발견처는 등록한 세션(`src_session`)으로 찾는다 — 대상 게이트가 그 값과
    호출 세션이 같음을 이미 봤고, 대기 재개(tick)에는 호출 세션이 없다. 로그
    실패는 삼킨다 — 등록·발사는 이미 사실이다."""
    failed, asked = line.startswith(_SPAWN_FAILED), _is_asked(row)
    if asked:       # 사람이 바란 일(이슈 #20432) — 뜬 줄은 화면 띄우기와 같은 머리, 자리를 기다리거나 거절된 줄은 안 떴으니 딴 머리
        head = (ASKED_FAIL_HEAD if failed else LAUNCH_REQ_HEAD if line.startswith("launched") else ASKED_HEAD)
    else:
        head = "[판 밖 발사 실패]" if failed else "[판 밖 발사]"
    mid = (row.get("src_mid") or "") if asked else ""
    origin = None
    try:
        origin = _spawn_origin(conn, row["src_session"])
        tracker.add_log(conn, row["id"], f"{head} {line[:200]}"
                        + (f" · 대화 {mid}" if mid else "")
                        + (f" · {'부탁받은 곳' if asked else '발견처'} #{origin}" if origin else ""))
        if origin:
            tracker.add_log(conn, origin, f"{head} #{row['id']} "
                                          f"{row['title']} — {line[:200]}")
    except sqlite3.Error:
        pass
    return origin


def _spawn_notify(row, origin, opts, line):
    """떴을 때 한 통, 발사가 실패했을 때 한 통(spec §6.4) — dedup `spawn-<N>`.
    대기(`wait:slot`)는 부르지 않는다 — 뜰 때 알린다.

    `launch-blocked` 는 여기서 또 안 보낸다(접면 리뷰 F7) — 그 줄을 만든
    `_auto_launch` 가 재발사 차단·프리플라이트 차단 자리에서 이미
    `launch_blocked` 알림을 보냈다. 여기서 또 `spawn` 실패 알림까지 겹치면
    같은 막힘 하나에 두 통이 뜬다. `launch-failed`·`launch-skipped` 는
    `_auto_launch` 가 알림을 안 보내는 줄이라 그대로 `spawn` 실패 알림을 낸다.
    문에 막힌 `launch-held` 는 실패가 아니라 안 보낸다(이슈 #20018)."""
    if line.startswith(("launch-blocked", launchgate.HELD_HEAD)):
        return
    iid = row["id"]
    asked = _is_asked(row)
    where = f"{'부탁받은 곳' if asked else '발견처'} #{origin} · " if origin else ""
    if line.startswith("launched"):
        title, prio = f"🚀 {'요청으로 띄움' if asked else '판 밖 발사'} #{iid} {row['title']}", 3
        body = where + "·".join([*(opts[k] for k in ("model", "effort") if opts.get(k)), f"{opts['ctx_max']}%"])
    else:
        title, prio = f"⛔ {'요청 발사' if asked else '판 밖 발사'} 실패 #{iid} {row['title']}", 4
        body = f"{where}{line[:300]}"
    try:
        notify.emit("spawn", title, body=body,
                    url=f"{OPS_SVC_BASE}/issues/{iid}", prio=prio,
                    issue_id=iid, dedup=f"spawn-{iid}", tags=["rocket"])
    except Exception:  # noqa: BLE001 — 알림이 발사 결과를 바꾸면 안 된다
        pass


def _spawn_fire(conn, row, why):
    """판 밖 발사 한 건(spec §6.2-4) — 고정 옵션으로 `_auto_launch` 를 부르고
    두 이슈 로그·알림을 남긴다. `handle_spawn_api` 와 `batch.resume_on_slot`
    이 같이 쓴다(발사 자리 목록은 `tracker.launch_queue` 주석). 반환은
    `_auto_launch` 의 한 줄이다.

    `auto_next=False` 는 박제값일 뿐이다 — 이슈 #1481 부터 이 세션이 `issue-followup` 으로
    넘기면 자식은 이 값과 상관없이 곧바로 뜬다(사용자 지시 「세션이 알아서 다음 회차 띄우면
    돼」). 그 자식은 `판밖발사` 표식을 물려받아 `--now` 재귀 금지가 그대로 걸리고, 넘김 사슬은
    `MAX_AUTO_CHAIN` 이 끊는다 — 넘김은 한 줄로 잇는 사슬이지 판 밖 발사의 갈래 불리기가 아니다.
    `skip_perms_override=True` — 사람 없는 순간 뜨는 무인 발사다(승인 대기열
    발사와 같은 이유, `launch_ready_now` 독스트링)."""
    asked = _is_asked(row)
    opts, kind = _spawn_opts(conn, asked), ROUND_ASKED if asked else ROUND_SPAWN
    try:
        line = _auto_launch(conn, row["id"], opts, auto_next=False, why=why,
                            skip_perms_override=True, by="event", acct_park=False, kind=kind)
    except sqlite3.Error as e:
        line = (f"launch-failed: DB 조회 실패({e}) — 이슈는 등록됐다, "
                "발사는 관제소에서")
    # 알림 본문은 실제로 쓴 값이다 — 판에 정한 값이 설정을 이겼으면 그 값(이슈 #1400).
    try:
        eff = effective_launch_opts(conn, row["id"], opts, kind=kind)
        # 켜지 않은 구동기의 저장값은 그 이름으로 뜨지 않는다 — 발사가 맞추는 대로 적는다(`driver.launch_values`).
        model, effort = driver.launch_values(eff["model"], eff["effort"])
        shown = {**opts, "model": model, "effort": effort}
    except sqlite3.Error:
        shown = opts
    _spawn_notify(row, _spawn_record(conn, row, line), shown, line)
    return line


def handle_spawn_api(iid, caller_sid):
    """POST /issues/<id>/spawn — 판 밖 발견 즉시 발사(spec §6).

    `bin/issue-new --now` 가 등록 직후 부르는 평문 경로다(attach 와 같은
    계약). `caller_sid` 는 호출 세션 id8(`X-Watchdog-Session`, 사람 터미널이면
    빈 값). 게이트는 위에서부터 차례로다 — 대상(404·409, 아무것도 안
    바꾼다) → 재귀 금지(200 not-launched, 등록만 남는다) → 계정 여유(200
    wait:slot, 표식 둘, 이슈 #20259) → 동시 상한(200 wait:slot, 표식 둘) → 발사(200, `_auto_launch` 의 한 줄). 발사 결과가
    무엇이든 등록은 이미 사실이라 되돌리지 않는다.

    owner 는 건드리지 않는다 — owner=claude 면 `_live_claude_active_count` 가
    이 세션들을 승인 대기열의 동시 상한(`launch.queue_cap`)에 세어 tick 의 자동
    발사를 막는다. 대가로 대기 중인 건은 판정 목록에 「미판정」으로 보인다(spec
    이 받아들였다)."""
    sid = caller_sid or ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"not-launched: 없는 이슈다(#{iid})"
            why = _spawn_target_error(conn, row, sid)
            if why:
                return 409, f"not-launched: {why} — 아무것도 안 바꿨다"
            if _spawned_session(conn, sid):
                line = ("not-launched: `--now` 로 뜬 세션은 다시 `--now` 로 띄우지 "
                        "않는다 — 등록만 됐다")
                _spawn_record(conn, row, line)
                return 200, line
            tag = _spawn_tag(row)
            if held := launchgate.acct_block(conn, "event", iid=iid, model=lambda: spawn_model(conn, row)):
                # 계정 여유가 없다(이슈 #20259) — 상한이 찬 것과 같은 대기로 둔다. 여유가 돌아온 `batch.resume_on_slot` tick 이 띄운다
                tracker.add_issue_tag(conn, iid, tag)
                tracker.add_issue_tag(conn, iid, tracker.WAIT_SLOT_TAG)
                line = f"wait:slot — {held} — {launchgate.when(held)} 관제소가 띄운다"
                _spawn_record(conn, row, line)
                return 200, line
            cap = _spawn_cap(conn, human=tag == ASKED_TAG)
            if _spawn_live_count(conn, _launch_agents()) >= cap:
                tracker.add_issue_tag(conn, iid, tag)
                tracker.add_issue_tag(conn, iid, tracker.WAIT_SLOT_TAG)
                full = (f"처리량 단계 {pace.NAMES[pace.level(conn)]}(바로 띄우기 동시 {cap})"
                        if cap < defaults.get(conn, "launch.spawn_cap") else f"바로 띄우기 동시 상한 {cap}")     # D8
                line = f"wait:slot — {full} — 자리가 나면 관제소가 띄운다"
                _spawn_record(conn, row, line)
                return 200, line
            # 태그를 **먼저** 단다 — `_auto_launch` 가 행을 다시 읽어 꼬리에
            # 판 밖 발사 세션 금지 줄을 싣는다(followup_block spawned).
            tracker.add_issue_tag(conn, iid, tag)
            line = _spawn_fire(conn, tracker.get(conn, iid),
                               "요청 즉시 발사" if tag == ASKED_TAG else "판 밖 즉시 발사")
            if launchgate.is_acct(launchgate.held_why(line)):
                # 위 문 뒤 발사 바로 앞에서 계정 여유에 막혔다(스냅숏이 그새 바뀌었다) — 자리 대기로 둬야 줄 꼬리
                # 「여유가 돌아오면 관제소가 띄운다」를 `batch.resume_on_slot` 이 지킨다(이슈 #20259 최종 리뷰 I2)
                tracker.add_issue_tag(conn, iid, tracker.WAIT_SLOT_TAG)
            return 200, line
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, (f"not-launched: 저장하지 못했다({e}) — #{iid} 는 "
                     "등록됐다, 발사는 관제소에서")


def _existing_decision_id(conn, log_id):
    """이 로그로 이미 만든 결정의 id(없으면 None). **별도 함수인 이유는
    그물 때문이다** — 사전 조회가 인라인이면 경합 복구 분기를 지나가는
    테스트를 쓸 수 없다(조회가 먼저 잡아 버린다)."""
    row = conn.execute("SELECT id FROM issue_decision WHERE log_id=?",
                       (log_id,)).fetchone()
    return row["id"] if row else None


def decision_from_log(conn, iid, log_id, text):
    """`[결정 필요]` 로그 한 줄 → 결정 행. 아니면 None.

    멱등이다 — 사전 조회가 대부분을 잡고, 조회와 INSERT 사이에 다른 커넥션이
    끼어든 경우는 `idx_decision_log` 가 지고 그 예외를 여기서 받아 상대가 만든
    행을 돌려준다. 백필(decisions.backfill)과 재시도가 같은 함수를 타므로
    "대부분 안전" 으로는 부족하다 — 진 쪽이 500 을 내면 백필이 중간에 죽는다.

    `carried_from` 은 넘기지 않는다(최종 리뷰 finding 4) — `tracker.
    parse_decision` 이 `(#N 이월)` 접두에서 뽑는 값은 **이슈 번호**인데,
    `add_decision(carried_from=...)` 칸은 이 함수 밖의 두 자리
    (`issues._carry_decisions`·`decisions._fold_carry_chains`)가 전부
    **결정 행 id** 로 채운다 — 여기서 이슈 번호를 그 칸에 넣으면 의미가
    섞인 값이 영구히 박힌다. 사슬 정보는 잃지 않는다 — 본문이 그대로
    남아 `decisions._fold_carry_chains` 가 같은 파서로 다시 뽑아 접을
    때 진짜(결정 id) 값으로 채운다."""
    if not (text or "").strip().startswith(tracker.DECISION_PREFIX):
        return None
    have = _existing_decision_id(conn, log_id)
    if have is not None:
        return have
    d = tracker.parse_decision(text)
    try:
        return tracker.add_decision(
            conn, iid, log_id=log_id, title=d["title"], body=d["body"],
            options=d["options"], default_opt=d["default_opt"],
            default_note=d["default_note"])
    except sqlite3.IntegrityError as e:
        if "log_id" not in str(e):
            raise            # seq 충돌 등은 add_decision 이 이미 다뤘다
        # 경합에서 졌다 — 상대가 만든 행이 정답이다.
        have = _existing_decision_id(conn, log_id)
        if have is None:
            raise            # log_id 충돌인데 행이 없다? 전제가 깨졌다
        return have


def _req_check_refusal(conn, iid, text):
    """CLI 가 올린 `[결정 필요]` 가 승인 뒤 점검 결정이면 거절문, 아니면 ''(이슈 #1975 설계 6.8).

    요건 이슈(요건이거나 요건에 달림)이고 새 절차의 점검 기록(`requirement.check_records`)이 있을 때만 본다 — 기록
    없는 이슈(배포 전에 뜬 세션)는 옛 절차대로 결정을 올린다. (가) 제목에 「받는 사람 점검」이 있거나, (나) 합격선
    구획·판 장부가 있고(`same_issue_track`) 글 어디에든 그 말이 있으면 거절한다. 출처 검사는 부르는 쪽 몫이다."""
    row = tracker.get(conn, iid)
    rid = requirement.req_of(row)
    if rid is None or not requirement.check_records(conn, iid):
        return ""
    phrase = requirement.CHECK_PHRASE
    if (phrase in (tracker.parse_decision(text)["title"] or "")
            or (same_issue_track(row["body"]) and phrase in text)):
        return REQ_CHECK_REFUSAL.format(req=rid)
    return ""


def _show_refusal_message(bad):
    """결정 카드의 포트 주소를 등록하지 못했을 때의 422 본문(평문 — `issue-ask` 가 그대로 찍는다)."""
    lines = ["결정을 올리지 않았다 — 카드에 실린 주소를 사내 망 밖에서도 열리게 관제소에 등록하지 못했다.",
             *(f"- {u}: {why}" for u, why in bad),
             "서버를 띄운 뒤 같은 명령으로 다시 올려라. 사내 망이나 VPN 이 있어야 열리는 주소(code-server 등)면 「볼 것」 라벨에 "
             "(사내 전용) 을 적어라 — 주소 뒤가 아니라 라벨에 적는다(주소 뒤에 적으면 카드가 링크로 못 읽는다). "
             "배경 줄(--bg)에 적은 주소면 그 줄 안에 (사내 전용) 을 적는다.",
             "다시 올리기 전에는 결정 대기 표식(issue-wait-decision)을 달지 마라."]
    return "\n".join(lines)


def _not_same(value):
    """`not_same` 칸(`2684,2690`) → 번호 튜플. 세션이 「같은 일이 아니다」로 지나는 번호다(이슈 #20836)."""
    return tuple(int(n) for n in re.findall(r"\d{1,9}", value or ""))


def _scope_card(text):
    """합격선 결정인가 — 제목이나 원문 머리(첫 「 — 」 앞)에 「합격선」이 있다(이슈 #20836)."""
    head = text[len(tracker.DECISION_PREFIX):].strip().split("\n", 1)[0].split(" — ", 1)[0]
    return "합격선" in head or "합격선" in tracker.parse_decision(text)["title"]


def _cli_decision_refusal(iid, text, *, approve="", not_same=(), kind=""):
    """세션 CLI 가 올린 `[결정 필요]` 글의 검사 한 벌 → 거절문(422 본문), 받으면 ''. 결정이 아닌 글과 사람 폼(`web`)·배치
    (`merge_worker` 의 선택지 없는 카드)는 대상 밖이라 '' 이다. `approve` 는 승인 카드의 종류(`decisions.lint_decision`)다. `not_same` 은 합격선의 「밖」 검사(`scopeout`)를 지나는 번호다. DB 오류(`sqlite3.Error`)는 부르는 쪽이 받는다. 로그 추가(`handle_log`)와 미리 검사(`handle_log_check`)가 함께 쓴다.

    출처는 `console.do_POST` 가 `tracker.set_src` 로 심은 값을 읽기만 한다. 로그와 결정은 쓰지 않는다 — 다만 마지막 검사가 카드에 실린
    이 머신 포트 주소를 `show` 표에 등록한다(그것이 검사다)."""
    if not text.startswith(tracker.DECISION_PREFIX) or tracker.src_kind_now() != "cli":
        return ""
    # 결정 글 검사(이슈 #1498) — 배경·보기별 결과·제안·이유가 빠졌으면 고칠 말을 돌려준다.
    import decisions as dmod    # 함수 안 — decisions 가 issues 를 부른다(`decision_card` 와 같은 관례)
    import showreg              # 함수 안 — 결정을 올릴 때만 쓴다
    problems = dmod.lint_decision(text, approve=approve)
    if problems:
        return dmod.lint_message(problems)
    if not kind and not approve:        # 종류를 단 물음은 `handle_settle` 이 기본값을 떼고 올린다(이슈 #20817)
        import settle                   # 함수 안 — settle 이 disposition 을 거쳐 이 모듈을 쓴다
        if refusal := settle.default_refusal(text):
            return refusal
    conn = tracker.connect()
    try:
        # 승인 뒤 점검 결정 거절(이슈 #1975 설계 6.8). 여기서 걸리면 포트를 등록하지 않는다.
        refusal = _req_check_refusal(conn, iid, text)
        if refusal:
            return refusal
        gone = _section_problems(conn, text)
        if gone:
            return dmod.lint_message(gone)
        # 합격선의 「밖」이 열린 이슈가 이미 하는 일인가(이슈 #20836). 포트를 등록하기 전에 거른다.
        if _scope_card(text):
            done = scopeout.refusal(conn, iid, text, not_same=not_same)
            if done:
                return done
        # 카드에 실린 이 머신 포트 주소를 사내 망 밖에서도 열리게 등록해 본다(이슈 #20059 판 3, 설계 4.4).
        bad = showreg.card_refusals(conn, text, issue=iid, told=tracker.src_pc_now(), session=tracker._src_now()[2])
    finally:
        conn.close()
    return _show_refusal_message(bad) if bad else ""


def _section_problems(conn, text):
    """결정 글의 「볼 것」이 가리키는 이슈 본문의 절이 지금 있나 → 고칠 말 목록(이슈 #20839). `#log12`·`#docs` 같은
    화면의 다른 자리(`issuesec.resolve`)와 없는 이슈는 건드리지 않는다."""
    import decisions as dmod    # 함수 안 — decisions 가 issues 를 부른다
    out = []
    for label, url in dmod.see_of(text):
        got = issuesec.ref(url)
        if got is None:
            continue
        iid, at = got
        row = tracker.get(conn, tracker.forward_sealed(conn, iid))
        if row is None:
            continue
        sid = issuesec.resolve(row["body"], at)
        if sid and sid != at:
            out.append(f"절 주소: 「볼 것: {label}」 은 /issues/{iid}#{sid} 로 적는다")
        elif sid == "":
            out.append(issuesec.missing_line(label, iid, at, row["body"]))
    return out


def section_reply(iid, at):
    """GET /issues/<id>/sec?at=<절> → (코드, HTML 조각). 결정 카드가 「볼 것」을 펼칠 때 받는다(web/seesec.js). 읽기만 한다. 없는 이슈는 404."""
    if config.request_ticket():      # 다른 콘솔의 표로 온 요청에는 글을 안 낸다(`around` 와 같다)
        return 404, ""
    conn = tracker.connect()
    try:
        row = tracker.get(conn, tracker.forward_sealed(conn, iid))       # 팀으로 올린 이슈의 옛 번호도 이슈 화면처럼 새 이슈로 간다
    finally:
        conn.close()
    return (404, "") if row is None else (200, issuesec.render(row, at))


def handle_log_check(iid, form):
    """POST /issues/<id>/log/check — 같은 글을 `/log` 에 올리면 거절될지 미리 본다(이슈 #20059 판 3 리뷰) → (코드, 평문). 로그도 결정도
    남기지 않는다. `bin/issue-ask` 가 알릴 말(`--note`)을 먼저 올리기 전에 부른다 — 결정이 거절되면 알릴 말만 남고, 고쳐 다시
    부르면 겹친다. `kind` 는 `/settle` 로 올릴 물음의 종류다. 토큰 검증은 console 라우팅 몫."""
    try:
        refusal = _cli_decision_refusal(iid, _norm_text(_f(form, "text")).strip(), not_same=_not_same(_f(form, "not_same")),
                                        kind=_f(form, "kind"))
    except sqlite3.Error as e:
        return 500, f"검사하지 못했다 — {e}"       # `_db_fail` 은 200 화면이라 CLI 가 통과로 읽는다
    return (422, refusal) if refusal else (200, "ok")


def _record_forks(conn, iid, did):
    """승인 묶음의 갈림길마다 물은 기록(이슈 #20794, `settle.record_forks`). 카드는 이미 섰다 — 지면 stderr 한 줄로 삼킨다."""
    import settle    # 함수 안 — settle 이 disposition 을 거쳐 이 모듈을 쓴다
    try:
        settle.record_forks(conn, did, iid, tracker.get_decision(conn, did))
    except sqlite3.Error as e:
        print(f"[settle] 갈림길 기록 실패 {did}: {e}", file=sys.stderr, flush=True)


def _save_log(conn, iid, text):
    """로그 한 줄과 그에 딸린 것 → (로그 번호, 만든 결정 번호 또는 None, 이슈 제목 — 결정이 없으면 ""). `handle_log` 와 정하는 길
    (`handle_settle`, 물을 때)이 함께 쓴다. 폰 알림은 커넥션을 닫은 뒤 부른 쪽이 `_notify_new_decision` 으로 낸다."""
    title, did = "", None
    lid = tracker.add_log(conn, iid, text, src_mid=tracker.src_mid_now())   # 짝 기록(이슈 #20161 판 2)
    if text.startswith(tracker.DECISION_PREFIX):
        did = decision_from_log(conn, iid, lid, text)
        if did is not None:
            # 조각의 결정 필요(이슈 #841 spec 8절) — 줄마다 새 lid 라 did 는 곧 새 결정이다.
            # 실패는 로그 저장을 막지 않는다(흔적만 남긴다).
            _record_coord_event(conn, iid, "decision",
                                lambda: tracker.parse_decision(text)["title"])
            _record_forks(conn, iid, did)
        row = tracker.get(conn, iid)
        title = row["title"] if row else ""
    # 조정 이슈에 남긴 조각의 발견 줄(이슈 #841) — 줄마다 그 조각의 발견 사건이다. 실패는
    # 로그 저장을 막지 않는다(흔적만 남긴다).
    _record_finding_events(conn, iid, text)
    if tracker.src_kind_now() == "web" and not text.startswith(tracker.DECISION_PREFIX):
        # 기술지원·조수 이슈(이슈 #2022·#20111) — 사람이 화면에서 남긴 기록은 산 세션에 새 턴으로 넘긴다. 세션이 CLI 로 남긴
        # `[현장]` 기록은 출처가 `cli` 라 되돌아 들어가지 않는다. 실패는 `forward` 가 로그 한 줄로 삼킨다.
        sessionchat.forward(conn, iid, text=text)
    if not text.startswith(tracker.DECISION_PREFIX):        # 물은 것은 맡긴 것이 아니다
        _entrusted(conn, iid)
    return lid, did, title


def handle_log(iid, form):
    """결정 로그 한 줄 추가. 목적지는 **항상 그 이슈 상세**다(다른 handle_* 처럼
    목록으로 돌아가지 않는다 — 방금 적은 로그를 그 자리에서 봐야 한다).

    다만 어느 화면에서 상세로 들어왔는지(`back`)는 그 상세 URL 에 실어 준다
    (이슈 #36): 안 실으면 로그를 한 줄 적는 순간 상세가 back 없이 다시 그려져,
    같은 화면의 저장·[다음으로] 버튼만 조용히 /issues 로 떨어진다. 값은
    `safe_back` 허용 목록을 지나므로 오픈 리다이렉트 표면은 없다.
    토큰 검증은 console 라우팅 몫.

    예외는 작업 흐름 패널의 짧은 작성칸(`back=flow`, 이슈 #1082)이다 — 흐름 목록(`/issues`)으로 돌아가 같은
    행에 포커스를 되찾는다(`flow.back_loc` 의 고정 값뿐).

    `fmt=json`(「내가 할 일」 메모 칸, 이슈 #20152 판 1)이면 302 대신 JSON 으로 답한다 — 성공 200
    `{"ok": true, "said": "메모를 남겼다", "lid", "undo": {"undo": "1", "lid"}}`, 빈 글과 `[` 로 시작하는 글(기록 머리라 메모
    칸이 숨긴다 — 저장하지 않는다)은 400 `{"ok": false, "said"}`, DB 오류 500. 그래서 이 길로는 `[결정 필요]` 결정이 안 생긴다.
    `undo=1&lid=N` 은 `fmt` 가 없어도 늘 JSON 으로 답한다(`_log_undo_json` — 방금 웹에서 남긴 메모 한 줄만 지운다)."""
    import flow     # 함수 안 — flow → merge_queue → batch → issues 순환
    if _f(form, "undo") == "1":
        return _log_undo_json(iid, form)
    as_json = _f(form, "fmt") == "json"
    back = safe_back(_f(form, "back"))
    loc = flow.back_loc(form) or detail_loc(iid, back)
    # textarea 제출이라 CRLF 로 온다(이슈 #142 다중행 전환) — 저장 전 정규화.
    text = _norm_text(_f(form, "text")).strip()
    if not text:
        if as_json:
            return _state_json(400, False, LOG_EMPTY)
        return 200, "", loc          # 빈 로그는 DB 를 건드리지 않고 그대로 되돌아간다
    if as_json and text.startswith("["):
        # 메모 칸의 길(이슈 #20152 R16) — 대괄호 머리는 기록 머리라 메모 토막(`mine.memo`)이 숨긴다. 남기면 「남겼다」 뒤에
        # 메모가 사라진 것처럼 보이니 아예 안 남긴다. 결정 줄(`[결정 필요]`)도 이 길로는 안 온다 — 메모 칸은 그 머리를 안 쓴다.
        return _state_json(400, False, LOG_BRACKET)
    try:
        refusal = _cli_decision_refusal(iid, text, not_same=_not_same(_f(form, "not_same")))      # 걸리면 로그도 결정도 남기지 않는다
    except sqlite3.Error as e:
        return _log_db_fail(e, as_json)
    if refusal:
        return 422, refusal, ""
    try:
        conn = tracker.connect()
        try:
            lid, did, title = _save_log(conn, iid, text)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _log_db_fail(e, as_json)
    if did is not None:
        _notify_new_decision(iid, did, title, text)
    if as_json:
        return _state_json(200, True, LOG_SAVED, lid=lid, undo={"undo": "1", "lid": lid})
    return 200, "", loc


def handle_settle(iid, form, caller_sid, *, agents=None):
    """POST /issues/<id>/settle — 종류(`settle.KINDS`)를 단 물음(이슈 #20794, `issue-ask --kind`) → (코드, 평문).

    칸은 `text`(조립한 `[결정 필요]` 글)와 `kind` 다. 글 검사는 `/log` 와 같은 한 벌이라 거절하면 아무것도 안 남는다. 정해도 되면
    (`settle.why_ask`) 권하는 보기로 답까지 적은 세션 자체 결정을 남기고(알림 없음), 아니면 `/log` 와 같은 길로 카드를 올린다. 승인이나 바깥
    일을 묻는 카드는 숫자 기본값을 떼고 올려 사람 답을 기다린다(`settle.waits`).
    어느 쪽이든 `settled` 에 한 줄을 적는다 — 권하는 보기가 하나로 안 정해진 물음만 빼고. 답의 첫 낱말이 「정했다」면 세션은 이어
    가고 「물었다」면 답을 기다린다. 판 밖 등록과 이슈 띄우기를 정했으면 둘째 줄이 할 일이다(`settle.next_step`). `caller_sid` 는 부른 세션의 id8, `agents` 가 None 이면 지금 산 세션을 새로 묻는다.

    404 는 내지 않는다 — 명령은 404 를 「이 주소가 없는 옛 콘솔」로 읽고 `/log` 로 다시 올린다. 토큰 검증은 console 라우팅 몫."""
    import decisions as dmod    # 함수 안 — decisions 가 issues 를 부른다
    import settle
    if tracker.src_kind_now() != "cli":     # 글 검사(`_cli_decision_refusal`)가 이 출처에만 돈다 — 다른 출처면 검사 없이 정해진다
        return 400, "이 주소는 bin/issue-ask 만 부른다"
    kind = _f(form, "kind")
    if kind not in settle.KINDS:
        return 400, f"모르는 종류다: {kind[:20]!r} — {'·'.join(settle.KINDS)} 중 하나다"
    text = _norm_text(_f(form, "text")).strip()
    if not text.startswith(tracker.DECISION_PREFIX):
        return 400, f"결정 글이 아니다 — {tracker.DECISION_PREFIX} 로 시작해야 한다"
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 400, f"없는 이슈다: #{iid}"
            refusal = _cli_decision_refusal(iid, text, not_same=_not_same(_f(form, "not_same")), kind=kind)
            if refusal:
                return 422, refusal
            q = tracker.parse_decision(text)
            if agents is None:
                agents = _launch_agents()
            why = settle.why_ask(conn, iid, kind, q, caller_sid, agents=agents)
            rec = settle.recommended(q)
            if not why:
                opts = q["options"]
                did, seq = dmod.record_self_decision(conn, iid, title=q["title"], chose=opts[rec - 1],
                                                     over=opts[:rec - 1] + opts[rec:], body=text, opt=rec)
                try:
                    settle.record(conn, did, iid, kind, rec, "settled")
                except BaseException:
                    dmod._undo_decision(conn, did)     # 저녁에 안 실리는 정한 것은 남기지 않는다
                    raise
                said = (f"정했다 {iid}.{seq}: {rec}) {settle.label(opts[rec - 1])} — 이어 가라. "
                        "사람은 저녁에 보고 틀리면 뒤집는다")
                step = settle.next_step(kind, q["title"], opts[rec - 1], f"{iid}.{seq}", cli_bin_for(auth.current()))
                return 200, f"{said}\n{step}" if step else said
            if settle.waits(tracker.get(conn, iid), kind, q):      # 기한 뒤 기본값으로 닫히면 사람 없이 승인된다(이슈 #20817)
                text = settle.drop_default(text)
                if text is None:
                    return 422, "승인이나 바깥 일을 묻는 물음인데 기본값을 떼지 못했다 — --kind 를 빼고 --wait 로 올린다"
            _lid, did, title = _save_log(conn, iid, text)
            seq = tracker.get_decision(conn, did)["seq"]
            if rec:
                try:
                    settle.record(conn, did, iid, kind, rec, "asked")
                except sqlite3.Error as e:      # 카드는 이미 섰다 — 지면 세션이 다시 올려 카드가 둘이 된다
                    print(f"[settle] 물은 기록 실패 {did}: {e}", file=sys.stderr, flush=True)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"남기지 못했다 — {e}"       # `_db_fail` 은 200 화면이라 CLI 가 올린 것으로 읽는다
    _notify_new_decision(iid, did, title, text)
    return 200, f"물었다 {iid}.{seq}: {why} — 답을 기다려라"


def handle_said(iid, form, caller_sid):
    """POST /issues/<id>/said — 사람이 보낸 말 하나를 어떻게 받았는지 남긴다(이슈 #20836, `bin/issue-said`) → (코드, 평문).

    칸은 `mid`(대화 번호나 결정 주소)·`act`(처리)·`line`·`what`·`now`·`why`·`to`·`for`·`not_moved` 다. 뜻과 거절은 `said.mark` 가 정한다.
    `caller_sid` 는 부른 세션의 id8 이다. 토큰 검증은 console 라우팅 몫."""
    import said
    try:
        conn = tracker.connect()
        try:
            got = said.mark(conn, iid, _f(form, "mid"), _f(form, "act").strip(), line=_f(form, "line"), what=_f(form, "what"),
                            now=_f(form, "now"), why=_f(form, "why"), to=_f(form, "to"), for_=_f(form, "for"),
                            not_moved=_f(form, "not_moved") == "1", sid=caller_sid)
        finally:
            conn.close()
    except said.Refused as e:
        return e.code, str(e)
    except sqlite3.Error as e:
        return 500, f"남기지 못했다. 다시 부른다 — {e}"
    return 200, got["text"]


# 기록 칸 JSON 길의 말(이슈 #20152 판 1 — 「내가 할 일」 메모 칸). `said` 에 「#n」 을 안 싣는다 — 브라우저가 붙인다.
LOG_SAVED = "메모를 남겼다"
LOG_EMPTY = "빈 메모는 남기지 않는다"
LOG_BRACKET = "대괄호로 시작하는 글은 기록 머리라 메모로 못 쓴다"
LOG_DROPPED = "메모를 지웠다"
LOG_NO_MEMO = "지울 메모가 없다. 아무것도 바꾸지 않았다"
LOG_NOT_LAST = "방금 웹에서 남긴 메모만 되돌린다. 아무것도 지우지 않았다"


def _log_db_fail(e, as_json):
    if as_json:
        return _state_json(500, False, f"남기지 못했다 — 아무것도 바뀌지 않았다({str(e) or e.__class__.__name__})")
    return _db_fail(e)


def _log_undo_json(iid, form):
    """기록 칸의 `undo=1&lid=N` — 방금 JSON 길로 남긴 메모 한 줄을 지운다(이슈 #20152 판 1). 답은 늘 JSON 이다.

    지우는 것은 **이 이슈에서 사람이 웹으로 쓴(`src_kind == "web"`) 대괄호 머리 아닌 줄 가운데 마지막 줄**뿐이다 — 되돌리기는
    「방금 남긴 메모」를 무르는 것이지 지우기 단추가 아니다. 세션(`cli` 등)이 쓴 줄, 기록 머리 줄(결정·옮김 — 짝이 깨진다),
    그 뒤에 다른 웹 메모가 붙은 옛 메모는 409 이고 아무것도 안 지운다. 없는 줄(다른 이슈의 번호 포함)은 404. 팀 이슈의 서버에
    간 줄은 409(`tracker.TeamRecordLocked` — 서버에 지우기가 없다). 꼴이 틀린 번호는 400."""
    lid = _f(form, "lid")
    if not re.fullmatch(r"[0-9]{1,12}", lid):
        return _state_json(400, False, LOG_NO_MEMO)
    try:
        conn = tracker.connect()
        try:
            r = conn.execute("SELECT text, src_kind FROM issue_log WHERE id=? AND issue_id=?", (int(lid), iid)).fetchone()
            if r is None:
                return _state_json(404, False, LOG_NO_MEMO)
            memo = (r["src_kind"] or "") == "web" and not (r["text"] or "").lstrip().startswith("[")
            last = conn.execute("SELECT id FROM issue_log WHERE issue_id=? AND src_kind='web' AND LTRIM(text) NOT LIKE '[%'"
                                " ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
            if not memo or last is None or last["id"] != int(lid):
                return _state_json(409, False, LOG_NOT_LAST)
            tracker.log_delete(conn, iid, int(lid))
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _state_json(409, False, f"지우지 않았다 — {e}")
    except sqlite3.Error as e:
        return _state_json(500, False, f"지우지 못했다 — 아무것도 바뀌지 않았다({str(e) or e.__class__.__name__})")
    return _state_json(200, True, LOG_DROPPED)


def _notify_new_decision(iid, did, title, text):
    """새 결정의 폰 알림 한 통 — `handle_log` 와 올리기 결정(`handle_promote_ask`)이 같이 쓴다.

    결정 카드 폰 알림(이슈 #107 4항) — 응답률 9/23 의 병목은 사람이 결정 요청이 뜬 걸 늦게 아는 것이다. 실패가
    본 동작(로그 저장)을 막으면 안 된다(사슬 완주 알림과 같은 계약). 재알림은 batch tick. 딥링크(이슈 #404) —
    결정이 여럿인 이슈에서 알림이 이슈 화면만 열면 사람이 어느 줄이 방금 온 건지 다시 찾아야 한다. 보내기·도달 시각
    박기·대화 면을 보는 중이면 미루기(이슈 #20173)는 `batch.push_new_decision` 이 한다(팀 결정 알림과 같은 길)."""
    try:
        import batch     # 지연 import — batch 가 issues 를 함수 안에서 부른다(순환 없음)
        batch.push_new_decision(iid, did, f"🧭 결정 필요: #{iid} {title}".strip(),
                                text[len(tracker.DECISION_PREFIX):].strip()[:300] or text)
    except Exception:  # noqa: BLE001 — 알림은 로그 저장의 부가 기능
        pass


def handle_promote_ask(iid, form):
    """POST /issues/<id>/promote-ask — 세션이 「팀으로 올리기」 결정을 올린다(이슈 #20080 spec 5.2, `bin/issue-promote-ask`).

    결정 글은 `teampromote.ask_text` 가 조립한다(기다리는 결정, 기본값 없음). 올릴 수 없는 이슈면 결정 없이 400 과
    까닭. 올리면 `[결정 필요]` 로그 → 결정 행 → 올리기 결정 표시(`promote_ask`) → 폰 알림(`handle_log` 와 같은 함수).
    사람이 화면에서 「팀 이슈로 올린다」를 고르면 답 요청 안에서 올린다(`teampromote.promote_on_answer`). 토큰은 console
    라우팅 몫. 본문은 평문이다 — CLI 가 그대로 찍는다.

    묻지 않고 올리기(이슈 #20092): site 설정 `[team] promote_without_asking`(기본 켬)이 켜져 있고 비밀값 패턴이 안
    걸렸으면 결정 없이 그 자리에서 올리고 `promoted #옛 → #새` 와 다음 명령을 낸다(`teampromote.promote_auto`). 설정이
    꺼졌거나 비밀값이 걸렸으면 위처럼 결정을 올린다 — 비밀값 까닭은 결정 배경 첫 줄이다."""
    import teampromote   # 늦은 import — teampromote 는 동기화 모듈을 싣는다
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, "없는 이슈다", ""
            why = teampromote.ask_refusal(conn, iid)
            if why:
                return 400, f"올리기 결정을 올리지 않았다 — {why}", ""
            go, note = teampromote.auto_check(conn, iid)
            if go:
                new_id, out = teampromote.promote_auto(conn, iid, note)
                return (200 if new_id is not None else 503), out, ""
            text, why = teampromote.ask_text(conn, iid, why_ask=note)
            if why:
                return 400, f"올리기 결정을 올리지 않았다 — {why}", ""
            lid = tracker.add_log(conn, iid, text)
            did = decision_from_log(conn, iid, lid, text)
            if did is None:
                return 400, "올리기 결정을 올리지 않았다 — 결정 행을 만들지 못했다", ""
            teampromote.record_ask(conn, did, iid)
            seq = tracker.get_decision(conn, did)["seq"]
            title = row["title"]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    _notify_new_decision(iid, did, title, text)
    return 200, (f"asked #{iid}.{seq} — 사람이 화면에서 「팀 이슈로 올린다」를 고르면 올라가고 "
                 "새 번호 알림이 온다"), ""


def handle_approve_ask(iid, form):
    """POST /issues/<id>/approve-ask — 세션이 승인 카드를 올린다(이슈 #20611, `bin/issue-ask --approve`).

    칸은 `kind`(`design`|`merge`|`launch`|`thoughts`)·`text`(조립한 결정 글)와, 머지 승인이면 `repo`(등록 저장소 키)·`branch`, 띄우기 승인이면
    `issues`(「위임대기」 이슈 번호들, 이슈 #20693), 녹음 지우기 승인이면 `ids`(지울 녹음, 이슈 #20838)다. 글은 보기 둘이 정해진
    꼴 그대로여야 한다(`decisions.lint_decision` — 첫 보기가 곧 승인이라 다른 글이면 사람이 모르고 승인한다). 무엇을 합치는지는
    관제소가 `repo`·`branch` 로, 무엇을 띄우는지는 `issues` 로, 무엇을 지우는지는 `ids` 로 적어 넣는다(`launchmode.card_text`). `check=1` 이면 거절될지만
    보고 아무것도 안 남긴다. 사람이 화면에서 「승인한다」를 고르면 답 요청 안에서 승인이 적힌다(`launchmode.approve_on_answer`).
    토큰은 console 라우팅 몫. 본문은 평문이다 — CLI 가 그대로 찍는다."""
    import decisions as dmod    # 함수 안 — decisions 가 issues 를 부른다
    import merge_predict
    kind, text = _f(form, "kind"), _norm_text(_f(form, "text")).strip()
    repo, branch = _f(form, "repo").strip(), _f(form, "branch").strip()
    if kind not in dmod.APPROVE_CARDS:
        return 400, f"모르는 승인이다: {kind[:20]!r} — {'·'.join(dmod.APPROVE_CARDS)} 중 하나다", ""
    if kind == "merge":
        spec = config.merge_repo(repo) if repo else None
        if not branch or spec is None:
            return 400, f"머지 승인에는 브랜치와 등록된 저장소 키가 있어야 한다(키: {' · '.join(sorted(config.MERGE_REPOS))})", ""
        path = os.path.expanduser(spec.get("path") or "")
        import merge_queue      # 함수 안 — merge_queue → batch → issues 순환
        # 어느 PC 의 브랜치인가(이슈 #20676) — 승인이 그 PC 의 것에만 서니 등록과 같은 자리로 정한다. 모르면 등록도 거절되니 묻지 않는다
        pc, why = merge_queue.caller_pc(tracker.src_pc_now())
        if not pc and not why:
            pc, why = merge_queue.shown_for(path, branch)
        if why:
            return 409, f"승인 카드를 올리지 않았다 — {why}", ""
        if (merge_queue.pull_branch(repo, pc, branch) if pc else
                merge_predict.branch_state(path, branch))[0] == "absent":
            return 400, f"{pc and pc + ' 의 '}저장소 {repo} 에 브랜치 {branch} 가 없다 — 이름과 저장소가 맞는지, 커밋했는지 확인한다", ""
    elif kind == "launch":
        repo = pc = ""
        try:
            branch = ",".join(str(n) for n in launchmode.launch_numbers(_f(form, "issues")))
        except ValueError:
            return 400, "띄우기 승인에는 띄울 이슈 번호가 있어야 한다 — --issues 20666,20667", ""
    elif kind == "thoughts":
        repo = pc = ""
        if launchmode.thoughts_door() is None:
            return 409, "승인 카드를 올리지 않았다 — 회의록 플러그인이 꺼져 있어 이 관제소에는 폰에서 녹음한 것이 없다", ""
        try:
            branch = ",".join(launchmode.thought_ids(_f(form, "ids")))
        except launchmode.NoThoughts as e:
            return 400, f"승인 카드를 올리지 않았다 — {e}", ""
    else:
        repo = branch = pc = ""
    try:
        problems = dmod.lint_decision(text, approve=kind)
        if kind == "merge" and not problems and not dmod.same_choice(text, launchmode.card_text(None, text, kind, repo, branch, pc)):
            problems = [f"승인 카드: 브랜치 이름 {branch} 을 넣으면 카드의 보기가 다르게 읽힌다 — 브랜치 이름을 바꾼다."]
        refusal = dmod.lint_message(problems) if problems else _cli_decision_refusal(
            iid, text, approve=kind, not_same=_not_same(_f(form, "not_same")))
        if refusal:
            return 422, refusal, ""
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, "없는 이슈다", ""
            if kind == "launch" and (why := launchmode.launch_ask_refusal(conn, launchmode.launch_numbers(branch))):
                return 422, f"승인 카드를 올리지 않았다 — {why}", ""
            if kind == "thoughts":
                launchmode.thought_cards(branch.split(","))      # 못 지울 것이 섞였으면 여기서 던진다 — `check` 도 같은 답을 듣게
            if _f(form, "check") == "1":
                return 200, "ok", ""
            did = launchmode.ask(conn, iid, text, kind=kind, repo=repo, branch=branch, **({"pc": pc} if pc else {}))
            _record_coord_event(conn, iid, "decision", lambda: tracker.parse_decision(text)["title"])
            d, title = tracker.get_decision(conn, did), row["title"]
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"올리지 못했다 — {e}", ""       # `_db_fail` 은 200 화면이라 CLI 가 올린 것으로 읽는다
    except launchmode.NoThoughts as e:
        return 422, f"승인 카드를 올리지 않았다 — {e}", ""
    except OSError as e:
        return 500, f"올리지 못했다 — {e.strerror or e.__class__.__name__}", ""
    _notify_new_decision(iid, did, title, d["body"])
    then = {"launch": f". 승인이 오면 번호마다 {config.CLI_BIN}/issue-launch <번호> 로 띄운다",
            "thoughts": f". 승인이 오면 {config.CLI_BIN}/thoughts --delete {iid}.{d['seq']} 로 지운다"}.get(kind, "")
    return 200, f"asked #{iid}.{d['seq']} — 사람이 화면에서 「승인한다」를 고르면 승인이 된다{then}", ""


def handle_secret_ask(iid, form):
    """POST /issues/<id>/secret-ask — 세션이 비밀값 하나를 청한다(이슈 #20726, `bin/issue-secret`).

    칸은 `name`(그 값의 이름)과 `why`(어디에 쓰나 한 줄)다. 같은 이름의 열린 카드가 있으면 새로 만들지 않고 그 주소를 낸다. 가장 최근
    카드에 쓸 수 있는 값이 있어도 만들지 않는다 — 새 카드가 그 값을 가린다. 값이 틀렸으면 `again=1` 로 다시 청한다. 값은 이 길로
    오지 않는다 — 사람이 `/secret/<번호>` 에서 넣는다(`secretask.fill`). 토큰은 console 라우팅 몫. 본문은 평문이다."""
    import secretask    # 함수 안 — secretask 가 decisions 를 싣는다
    name, why = _f(form, "name").strip(), _norm_text(_f(form, "why")).strip()
    if refusal := secretask.ask_refusal(name, why):
        return 400, f"청하지 않았다 — {refusal}", ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, "없는 이슈다", ""
            if row["state"] == "done":
                return 409, "닫힌 이슈다 — 비밀값은 열린 이슈에서만 청한다", ""
            if tracker.is_ask(conn, iid):      # 그 물음은 요청 카드에서만 답해 값을 받을 수 없다
                return 409, "팀원 요청 이슈에서는 비밀값을 청하지 못한다 — 일하는 이슈에서 청한다", ""
            if _f(form, "again") != "1" and (kept := secretask.filled_card(conn, iid, name)) is not None:
                return 200, (f"asked #{iid}.{tracker.get_decision(conn, kept)['seq']} — 이미 값이 들어 있다. "
                             "값이 틀렸으면 --again 으로 다시 청한다"), ""
            have = secretask.open_card(conn, iid, name)
            did = secretask.ask(conn, iid, name, why)
            d, title = tracker.get_decision(conn, did), row["title"]
            if have is None:
                _record_coord_event(conn, iid, "decision", lambda: d["title"])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"올리지 못했다 — {e}", ""       # `_db_fail` 은 200 화면이라 CLI 가 올린 것으로 읽는다
    if have is not None:
        return 200, f"asked #{iid}.{d['seq']} — 이미 청한 카드가 답을 기다린다", ""
    _notify_new_decision(iid, did, title, d["body"])
    return 200, f"asked #{iid}.{d['seq']} — 사람이 값 넣는 화면(/secret/{did})에서 넣으면 결정에 답이 온다", ""


PROOF_ASK_MAX = 128 * 1024      # 본문 상한 — 발사문의 상한은 `proofask.PROMPT_MAX` 다


def handle_proof_ask(iid, raw):
    """POST /issues/<id>/proof-ask — 상자(API 세션)가 제 일의 독립 확인을 청한다(이슈 #20731) → (코드, JSON 사전).

    본문은 `{"request", "items", "widths"?}` 이고 세션의 판정과 증거는 받지 않는다. 받아도 아무것도 안 뜬다 — 사람이 `/proof-ask/<결정 번호>` 에서
    발사문을 읽고 누른 때만 뜬다. 같은 항목표의 카드가 답을 기다리면 그 카드를 낸다. Claude 를 못 쓰는 관제소면 까닭과 함께 거절한다."""
    import proofask    # 함수 안 — proofask 가 decisions 와 dispatch 를 싣는다
    try:
        conn = tracker.connect()
        try:
            did, new = proofask.ask(conn, iid, raw)
            d, title = tracker.get_decision(conn, did), tracker.get(conn, iid)["title"]
            n = proofask.outcome(conn, iid)["n"]
            if new:
                _record_coord_event(conn, iid, "decision", lambda: d["title"])
        finally:
            conn.close()
    except proofask.Refused as e:
        return e.code, {"error": str(e)}
    except (sqlite3.Error, OSError) as e:
        return 500, {"error": f"청하지 못했다 — {e}"}
    if new:
        _notify_new_decision(iid, did, title, d["body"])
    return 200, {"did": did, "addr": f"{d['issue_id']}.{d['seq']}", "url": f"/proof-ask/{did}", "new": new, "n": n, "warn": proofask.warnings(raw)}


def _log_edit_refused(iid, lid, form, text, alive):
    """고치려던 기록이 그 사이 지워졌다(이슈 #20683) — 돌려보내면 브라우저가 받아진 것으로 읽어 친 글을 지우니, 까닭과 친 글을 그 자리에
    그린다. 이슈가 있으면 그 글을 새 기록으로 적을 수 있다. 결정 줄은 새로 적으면 결정이 또 생기니 글만 보인다."""
    again = alive and not text.startswith(tracker.DECISION_PREFIX)
    return 200, ui.page(
        "이슈",
        ui.alert("저장하지 못했다", "고치던 기록이 없어졌다", "다른 창에서 지웠다. 친 글은 아래에 그대로 있다")
        + f'<div class="card"><form action="{ui.base()}/issues/{iid}/log" method="post" data-draft="log-edit:{int(lid)}" data-draft-redrawn>'
        + ui.hidden("token", _f(form, "token")) + ui.hidden("back", safe_back(_f(form, "back")))
        + f'<textarea name="text" rows="8">{ui.esc(text)}</textarea>'
        + ('<div class="btns"><button type="submit" class="btn sm">새 기록으로 적기</button></div>' if again else "")
        + "</form></div>" + _back_card(iid), active="/issues"), ""


def handle_log_edit(iid, lid, form):
    """댓글·결정 로그 한 건 수정(이슈 #142 3항). 빈 본문은 저장하지 않고
    편집 폼으로 돌려보낸다 — 지우려면 삭제 버튼을 명시로 눌러야 한다. 그 기록이 없으면 `_log_edit_refused`."""
    back = safe_back(_f(form, "back"))
    text = _norm_text(_f(form, "text")).strip()   # handle_log 와 같은 정규화
    try:
        conn = tracker.connect()
        try:
            if text and not tracker.log_update(conn, iid, lid, text):
                return _log_edit_refused(iid, lid, form, text, tracker.get(conn, iid) is not None)
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _team_locked_fail(iid, e)
    except sqlite3.Error as e:
        return _db_fail(e)
    if not text:
        return 200, "", detail_loc(iid, back) + (
            ("&" if "?" in detail_loc(iid, back) else "?")
            + f"editlog={lid}#log{lid}")
    return 200, "", detail_loc(iid, back) + f"#log{lid}"


def handle_log_delete(iid, lid, form):
    back = safe_back(_f(form, "back"))
    try:
        conn = tracker.connect()
        try:
            tracker.log_delete(conn, iid, lid)
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _team_locked_fail(iid, e)
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", detail_loc(iid, back)


def handle_delete(iid, form):
    back = safe_back(_f(form, "back"))
    try:
        conn = tracker.connect()
        try:
            deleted = tracker.delete(conn, iid)
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _team_locked_fail(iid, e)
    except sqlite3.Error as e:
        return _db_fail(e)
    if deleted:
        # 행이 실제로 지워졌을 때만 파일을 지운다 — 없는 이슈에 대고 지우면
        # 같은 id 로 새 이슈가 생길 일은 없지만, 남의 디렉터리를 만들 이유도 없다.
        issue_report.delete_all_files(iid)
        issue_file.delete_all_files(iid)
    return 200, "", back


def _resolve_sid(bg_id):
    """발사 직후 bg id → 세션 전체 uuid(`/ai` 대화 딥링크용). 못 구하면 빈
    문자열 — 발사 자체는 이미 성공이라 여기서 실패를 화면에 올리지 않는다
    (링크만 빠진다). id 8자가 uuid 앞 8자라 대조는 id 로 한다.

    다른 구동기의 세션은 그 구동기에 먼저 묻는다 — `agents()` 는 Claude 목록을 못 읽으면 통째로 지고, 그때 빈 값으로 남으면 세션이
    끝난 뒤 대화 화면이 기록을 못 찾는다."""
    try:
        for r in driver.live_rows():
            if r["bg"] == bg_id:
                return r["sid"]
    except driver.DriverError:
        pass
    try:
        for a in dispatch.agents():
            if a["id"] == bg_id:
                return a["sid"]
    except Exception:  # noqa: BLE001 — 딥링크는 있으면 좋은 것, 없으면 없는 대로
        pass
    return ""


def handle_report_delete(iid, rid, form):
    """리포트 한 장 삭제(행 + 파일). 되돌아갈 곳은 항상 그 이슈 상세다 —
    handle_log 와 같은 이유로 `back` 을 폼에서 받지 않는다(오픈 리다이렉트 표면
    없음). 없는 리포트를 지우려 해도 302 로 되돌아간다: 다른 탭에서 이미
    지웠다는 뜻이고, 화면을 다시 그리면 사라져 있는 것이 곧 답이다."""
    loc = f"/issues/{iid}"
    try:
        conn = tracker.connect()
        try:
            issue_report.delete(conn, iid, rid)
        finally:
            conn.close()
    except tracker.TeamRecordLocked as e:
        return _team_locked_fail(iid, e)
    except sqlite3.Error as e:
        return _db_fail(e)
    return 200, "", loc


# 프리플라이트 인터스티셜이 되싣는 발사 폼 키 — 여기 없는 키는 재제출에서
# 사라진다(발사 폼과 함께 늘려야 하는 목록).
_LAUNCH_FORM_KEYS = ("prompt", "prompt_base", "mode", "model", "effort", "perm_mode",
                     "skip_perms", "notify", "ctx_max", "back", "pc", "prompt_raw", "to_places")


def _resubmit(form):
    """받은 발사 폼을 다시 보낼 숨은 칸들. `pc`·`prompt_raw`·`to_places` 는 다른 PC 가 있는 폼에만 있다."""
    return "".join(ui.hidden(k, _f(form, k)) for k in _LAUNCH_FORM_KEYS if k not in ("pc", "prompt_raw", "to_places") or _f(form, k))


def _launch_agents():
    """발사 직전 살아 있는 세션 조회 — 실패는 None(모름). 이슈 #106 4항.

    콘솔의 8초 캐시(`console.live_agents`)를 안 쓰고 새로 묻는다: 이 판정이
    쓰이는 자리는 "지금 띄워도 되나" 하나뿐이라, 8초 전 스냅샷으로 방금 뜬
    세션을 놓치면 경고 자체가 무의미하다. 순환 import 도 피한다(console 이
    issues 를 쓴다). 실패를 '없다'로 접지 않는 것이 계약이다 — 모름(None)을
    어떻게 다룰지는 부르는 쪽이 정한다. 승인 대기열 발사(`_live_claude_active_count`
    → `launch_ready_now`·`batch.fill_launch_queue`, 이슈 #914)는 세션 수를 모르면
    안 띄운다(fail-closed). 판 밖 발사의 동시 상한(`_spawn_live_count`)만 모르면
    띄운다(fail-open)."""
    try:
        return {a["id"]: a for a in dispatch.agents()}
    except Exception:  # noqa: BLE001 — 검사가 발사를 죽이면 본말전도
        return None


def live_sessions_of(conn, iid, agents):
    """이 이슈에 붙은 세션 중 **지금 도는 것**의 (bg_id, 상태) 목록(이슈 #106).

    `agents` 가 None(조회 실패)이면 빈 목록 — 모르는 것을 '있다'고 말하지
    않는다. 살아 있음의 판정은 목록 화면의 세션 표식과 같다(`_agent_live`):
    프로세스가 있는 working·blocked 만 산 것으로 센다."""
    if not agents:
        return []
    out = []
    for r in tracker.sessions_for(conn, iid):
        bg_id = r.get("bg_id") or ""
        a = agents.get(bg_id) if bg_id else None
        if _agent_live(a):
            out.append((bg_id, a["state"]))
    return out


# `_live_claude_active_count` 의 `agents` 자리 — 안 넘겼다(여기서 묻는다)와 None(조회가 이미 실패했다)을 가른다.
_UNSET = object()


def live_unknown():
    """조회가 실패해 살아 있는 세션 수를 모를 때의 이유. `launch_ready_now` 의 「대기」 줄과 `batch.fill_launch_queue` 의 요약이 한 글을 쓴다."""
    return f"살아 있는 세션 수를 모른다({driver.agents_word()} 조회 실패)"


def _live_claude_active_count(conn, agents=_UNSET):
    """승인 대기열 발사 상한 전용(`launch_ready_now`·`batch.fill_launch_queue`;
    이슈 #703 최종 리뷰 I1) — `tracker.claude_active_count` 와 달리 **살아 있는
    세션**과 교집합한다.

    세션이 죽어도(크래시·컨텍스트 소진·`--end` 409 게이트에 막혀 포기)
    이슈가 doing 에 남으면, DB 상태만 보는 상한은 그 자리를 영원히 슬롯
    하나로 센다 — `doing→open` 되돌림이 이 저장소 어디에도 없다
    (`batch.sweep_finished` 는 세션만 멎고 이슈 상태는 안 건드리고,
    `batch.hold_undecided_issues` 의 hold→open 되돌림은 옛 결정 차단 보류 전용이다).
    죽은 doing 이 둘이면 이 상한이 늘 0 — spec §7 은 애초에 "살아 있는
    bg 세션이 동시 상한에 닿았을 때"라고 썼다, DB 상태가 아니라.

    **`agents` 조회가 실패했으면(None) 0 이 아니라 None(모름)을 돌려준다** — 호출자는 이번에는
    안 띄운다(이슈 #914 spec 8, 상한은 동시 실행이 기계를 터뜨리지 않게 하려는 것이다). 0 으로
    접으면 매 tick 이 「자리가 상한 전부」로 읽어 이미 도는 세션 위에 상한만큼을 또 얹고(승인
    대기열이 빌 때까지), 같은 ssh 가 끊긴 날에는 발사가 줄줄이 실패해 승인된 이슈가 사람
    몫으로 넘어간다. **DB 상태로 되접어 세지도 않는다** — 위 문단의 버그("DB 상태를 액면 그대로 믿어
    죽은 세션이 상한을 영원히 잠근다")가 그대로 되살아난다. 모르면 센 척하지 않고 모른다고
    돌려주며, 조회가 돌아오면 다음 호출이 바로 센다. `{}` 는 조회는 됐고 산 세션이 없다는 0 이다.
    `agents` 를 넘기면(이미 조회한 호출자 — tick) 다시 안 묻는다."""
    if agents is _UNSET:
        agents = _launch_agents()
    if agents is None:
        return None
    rows = tracker.claude_active_rows(conn)
    return sum(1 for row in rows if live_sessions_of(conn, row["id"], agents))


# 프리플라이트가 어느 문에서 왔는지 — (재제출 action, 돌아갈 곳, 돌아가기
# 라벨, 켜지는 탭, 제목 명사) 다섯이 한 벌로 움직인다. 기본은 이슈 문.
def _issue_origin(iid):
    return (f"/issues/{iid}/session", f"/issues/{iid}", "이 이슈로 돌아가기",
            "/issues", "이슈")


# 한 번 누름이 `pf_seen` 으로 견주는 경고 종류 — 「판 짜기 권함」(`missing_ms`)은 경고가 아니라 넣지 않는다(이슈 #1487
# 결정 6, 「한 번 누름 계약」 서버 갈래 3).
PF_KINDS = ("unreach", "blocked")


def preflight_kinds(row, conn=None, *, iid=None, probe=True):
    """발사 전 확인(프리플라이트)이 무엇을 세우나 — 화면 없이 판정만(이슈 #1487).

    `{"results", "fail", "unreach", "blocked", "missing_ms"}`. `results`·`fail` 은
    `preflight.check_body` 그대로(닿지 않는 자원 표와 한 줄 요약), `unreach` 는 그 가운데 실패한 줄(실패가 없으면
    빈 목록), `blocked` 는 미완 선행 번호들, `missing_ms` 는 판 짜기 권함이다. 판이 여럿인 이정표라고 분할을
    권하지 않는다 — 같은 이슈에서 판마다 머지로 잇는다(이슈 #1779). 발사 전 확인 화면(`_preflight_page`)과 한 번 누름(`_quick_launch`)이 같이 쓴다.

    **검사 자체의 실패는 통과다**(fail-open) — 도달성 검사가 터지면 표가 비고, DB 조회가 터지면 선행은
    안 선 것으로 친다. 검사가 발사를 죽이면 본말전도다. `conn` 을 주면 그 연결로 묻고, 안 주면 새로 열어 닫는다.
    `iid` 를 안 주면 `row["id"]` 다. `probe=False` 면 닿지 않는 자원은 재지 않는다(`results` 빈 목록) — 이슈 상세 머리
    줄은 선행 미완만 그릴 때 재고, 닿지 않는 자원은 늦게 재는 조각이 따로 잰다(이슈 #1487 결정 28)."""
    iid = row["id"] if iid is None else iid
    try:
        results, fail = preflight.check_body(row["body"]) if probe else ([], "")
    except Exception:  # noqa: BLE001 — 검사 실패로 발사를 막지 않는다
        results, fail = [], ""
    # 본문 없는 이슈는 판 짜기를 권하지 않는다 — 계획 세션에 줄 재료가 없다.
    # 합격선(`issue-scope`)이 있는 이슈도 권하지 않는다 — 이번 판이 이미 닫혔다(이슈 #1283:
    # 이정표 마커만 봐서 합격선을 붙이고 띄운 발사도 이 카드에 멈췄다, #1216).
    missing_ms = bool((row["body"] or "").strip()) \
        and not has_milestone(row["body"]) and not has_scope(row["body"])
    # 선행 미완 경고(이슈 #192) — 미완 선행이 남았는데 발사하면 세션이 아직
    # 안 끝난 부분을 붙들고 있을 수 있다. 차단이 아니라 경고다 — 부분 착수는
    # 정당한 선택일 수 있다(_deps_block 과 같은 논거). 조회 실패는 통과
    # (다른 신호와 같은 fail-open).
    blocked = []
    try:
        c = conn if conn is not None else tracker.connect()
        try:
            blocked = tracker.open_blockers_map(c, [iid]).get(iid, [])
        finally:
            if conn is None:
                c.close()
    except sqlite3.Error:
        pass
    return {"results": results, "fail": fail,
            "unreach": preflight.failures(results) if fail else [],
            "blocked": blocked, "missing_ms": missing_ms}


def preflight_shown(pf):
    """`preflight_kinds` 의 답에서 선 경고 종류(`PF_KINDS` 차례) — 한 번 누름의 `pf_seen` 과 견주는 값.
    「판 짜기 권함」은 들지 않는다."""
    on = {"unreach": bool(pf.get("fail")), "blocked": bool(pf.get("blocked"))}
    return [k for k in PF_KINDS if on[k]]


def _preflight_page(iid, row, form, origin=None, *, pf=None, quick=False):
    """발사 전 프리플라이트 인터스티셜(이슈 #107 5항 — '' = 통과, 아니면 확인
    화면 HTML). 도달성 실패·이정표 부재를 발사 **전에** 사람에게 보인다 —
    같은 실패를 세션 끝에서 발견하면 남은 예산이 인계문 쓰기에 쓰인다(전수
    점검 실측 6회). 하드 게이트가 아니라 안내다: 「그래도 띄우기」가 폼 값을
    그대로 되실어 pf_force=1 로 재제출한다. 검사 자체의 실패는 통과 — 검사가
    발사를 죽이면 본말전도다.

    산 세션 경고는 가드 화면(`_guard_page`)으로 옮겼다(이슈 #841) — 경고가 아니라
    거절이다.

    **`origin` 은 재제출 주소를 부르는 쪽이 정한다**(이슈 #354 코드리뷰
    Critical-3). 옛 판은 재제출 action 이 `/issues/<id>/session` 하나로 박혀
    있어, 인박스에서 발사한 조각이 이 화면을 만나면 「그래도 띄우기」(옛 「그대로 발사」)가
    `inbox.handle_launch` 를 **안 타고** 곧장 이 모듈로 들어갔다 — 승격이
    그 안에만 있으므로 `kind='idea'` 인 행에 세션·로그·리포트·커밋이 붙었다.
    그 상태는 `/verdict`(issue_task 조인)·`/issues`(뷰) 둘 다 배제하고
    `/inbox` 는 세션을 안 그려서 **살아 있는 세션 산출물에 닿을 화면이
    0** 이 된다 — 이 판이 막으려던 함정("세션 없는 이슈")의 정확한 짝이다.
    게다가 방아쇠가 예외적이지 않다: `missing_ms` 는 "본문 있는 조각" 전부라
    두 줄 이상 던진 조각의 **기본 경로**다.

    이 매개변수 하나로 승격이 문 하나 뒤에 남는다 — 인박스 문은
    `/inbox/<id>/launch` 로 되돌아오고 그 핸들러가 pf_force 를 그대로
    통과시켜(`dict(form)` 복사) 이 모듈로 다시 들어온다.

    무엇이 서는지는 `preflight_kinds` 가 잰다 — 이슈 상세 머리 줄의 경고 줄과 한 번 누름이 같은 판정을 쓴다.
    `pf` 를 주면 그 판정을 그대로 쓴다(방금 잰 것을 다시 두드리지 않는다).

    `quick`: 「옵션 바꿔 띄우기」 접이의 한 번 누름이 그려지지 않은 경고를 만났다(이슈 #1487 리뷰). 머리 줄로 302 하면
    접이가 처음 값으로 다시 그려져 고친 값이 버려지므로 이 화면이 그 값을 되싣는다. 재제출은 한 번 누름 그대로
    (`quick=1`·`fold=1`, 쉬는 세션을 멈추고 띄우던 것이면 `stop_first=1` 도)라 뜬 뒤 머리 줄로 돌아간다. `pf_force` 대신 이
    화면이 그린 종류를 `pf_seen` 으로 실어 정지 앞·뒤 경고 확인이 그대로 탄다 — 화면이 열린 사이 새 종류가 서면 멈추지
    않고 이 화면이 다시 뜬다."""
    if pf is None:
        pf = preflight_kinds(row, iid=iid)
    results, fail, missing_ms = pf["results"], pf["fail"], pf["missing_ms"]
    blocked = pf["blocked"]
    if not fail and not missing_ms and not blocked:
        return ""
    act, back_href, back_label, active, noun = origin or _issue_origin(iid)
    token = _f(form, "token")
    cards = ""
    if fail:
        items = "".join(
            '<div class="row"><div class="row-main"><div class="row-detail">'
            f'{ui.icon("check_circle" if r["ok"] else "report_problem")} {ui.esc(r["label"])} — '
            f'{ui.esc(r["detail"])}</div></div></div>' for r in results)
        cards += (
            '<div class="card"><div class="card-head">'
            f'<span class="card-title">{config.PREFLIGHT_UNREACHABLE}</span>'
            + ui.pill("warn", f'{len(preflight.failures(results))}건')
            + '</div><p class="meta">본문에서 뽑은 자원 일부에 지금 닿지 '
            '않는다 — 이대로 띄우면 세션이 같은 벽에서 인계문을 쓰게 된다.'
            '</p>' + items + '</div>')
    # 이슈 namespace 조작(판 짜기)은 **이슈 문에서만** 낸다
    # (이슈 #354 코드리뷰 Critical-3 의 짝). 조각은 아직 이슈가 아니라 그
    # 버튼들이 `/issues/<id>/…` 로 나가는데, 그 끝은 조각을 이슈처럼 그리는
    # 상세 화면이고 거기 발사 버튼은 이제 조각을 거절한다(위 kind 가드) —
    # 즉 조각에게 그 문은 막다른 길이다. 조각의 판 짜기는 발사(=승격) 뒤에
    # 그 이슈에서 한다. 경고 문구 자체는 조각에도 유효하므로 그대로 낸다.
    issue_door = origin is None
    if missing_ms:
        cards += (
            '<div class="card"><div class="card-head">'
            f'<span class="card-title">{config.PREFLIGHT_ADVICE}</span></div>'
            '<p class="meta">고사양 모델이 분량(크기·판수)을 재고 착수 계획 '
            '또는 분할안을 먼저 산출해 본문에 붙일 수 있다(수 분 소요, 완료 시 '
            '폰 알림). 산출 뒤 다시 띄우면 계획이 프롬프트에 실린다.</p>'
            + (f'<form action="{ui.base()}/issues/{iid}/milestone-launch" method="post" '
               'style="margin:0">' + ui.hidden("token", token)
               + f'<div class="btns end"><button type="submit" class="btn sm ghost">'
               f'{ui.icon("checklist")} 판부터 짜기(지금은 안 띄움)'
               '</button></div></form>' if issue_door else
               '<p class="meta">판 짜기는 이슈에서 한다 — 「그래도 띄우기」를 누르면 '
               f'{ui.esc(noun)}이 이슈로 올라가고, 그 뒤 이슈 화면에서 '
               '누를 수 있다.</p>')
            + '</div>')
    if blocked:
        ids = " ".join(f"#{d}" for d in blocked)
        cards += (
            '<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("link")} 선행 미완'
            '</span>' + ui.pill("warn", f"{len(blocked)}건")
            + '</div><p class="meta">선행이 끝나기 전에 띄우면 부분 착수다 — '
            f'{ui.esc(ids)} 를 먼저 끝내거나, 걸린 부분은 건너뛰고 보고할 '
            '거면 「그래도 띄우기」를 눌러라.</p></div>')
    resubmit = _resubmit(form)
    stop = quick and _f(form, "stop_first") == "1"
    if quick:
        # 접이 재제출은 `pf_force` 를 싣지 않고 그린 종류(`pf_seen`)를 싣는다(이슈 #1487 재리뷰) — `pf_force` 면 정지 앞·뒤
        # 경고 확인이 둘 다 꺼져, 이 화면이 열린 사이 새로 선 경고를 안 보인 채 쉬는 세션을 멈추고 띄웠다. `fold=1` 이라
        # 새 종류가 서면 서버가 이 화면을 고친 값 그대로 다시 낸다.
        resubmit += (ui.hidden("quick", "1") + ui.hidden("fold", "1")
                     + ui.hidden("pf_seen", ",".join(preflight_shown(pf)))
                     + (ui.hidden("stop_first", "1") if stop else ""))
    else:
        resubmit += ui.hidden("pf_force", "1")
    label = (f'{ui.icon("restart_alt")} 그래도 멈추고 이 옵션으로 띄우기' if stop
             else f'{ui.icon("play_arrow")} ' + ui.esc(at_pc("그래도 띄우기", _form_pc(form))))
    cards += (
        '<div class="card">'
        f'<form action="{ui.addr(ui.esc(act))}" method="post" style="margin:0">'
        + ui.hidden("token", token) + resubmit
        + f'<button type="submit" class="btn wide">{label}</button></form></div>'
        + _back_card(iid, back_href, back_label))
    return ui.page(f"{noun} #{iid} 발사 전 확인", cards, active=active)


def _stop_for_manual(conn, iid, *, pick=None, wait_s=None, sleep=None, clock=None):
    """수동 「멈추고 다시 띄우기」의 정지 — (정지했나, 못 한 사유)(이슈 #841 spec 9.2).

    사람이 화면에서 누른 정지라 관제소가 띄운 세션인지는 묻지 않는다(자동 발사의
    `sessguard.clear_for_launch` 는 관제소 세션만 정지한다). 조회 실패·인계 잠금·일하는
    세션이 하나라도 있으면 아무도 정지하지 않고 `check_start` 의 사유를 돌려준다 — 화면이
    그 경우엔 단추를 안 내지만 낡은 탭이 눌릴 수 있다. 쉬는 세션뿐이면 하나씩
    `sessguard.stop_confirm`(`claude stop` 을 보내고 레지스트리에서 사라질 때까지 최대 15초)
    하고, 하나라도 못 멈추면 거기서 멈추고 그 사유를 돌려준다. `wait_s`·`sleep`·`clock` 은
    `stop_confirm` 으로 그대로 넘어간다 — 테스트가 실제로 자지 않는 자리다.

    다 멈춘 뒤 같은 인자로 `check_start` 를 한 번 더 재서 아직 거절이면 그 사유를 돌려준다
    (발사하지 않는다). `stop_confirm` 은 bg id 로만 사라졌는지 보는데 산 세션 판정은
    sessionId 로도 잇는다 — DB 의 bg id 와 레지스트리 jobId 가 어긋난 세션은 정지 확인이
    통과해도 살아 있다(`sessguard.clear_for_launch` 와 같은 빈틈). 화면을 연 뒤 세션이 이미
    사라졌으면 멈출 것이 없다 — `(True, "")` 이고 로그도 안 남긴다.

    판정은 `_stop_with_look` 이 한다 — 한 번 누름은 거기서 머리 줄로 돌려보낼 까닭(`look=`)도 받는다."""
    ok, why, _look = _stop_with_look(conn, iid, pick=pick, wait_s=wait_s, sleep=sleep, clock=clock)
    return ok, why


def _guard_look(v, stop_first=False):
    """`sessguard.check_start` 의 거절 → 한 번 누름이 머리 줄로 실을 `look=` 값(이슈 #1487 「한 번 누름 계약」 서버
    갈래 2). 등록부 조회 실패는 `regerr`, 인계 잠금은 `lease`, 산 세션은 `live` — 다만 「멈추고 다시 띄우기」
    (`stop_first`)에서 일하는 세션이 걸리면 멈추려는 사이 일을 다시 시작한 것이라 `busy` 다. 다른 PC 가 닿지 않거나 거기 띄웠는지
    모르면 `far` 다(이슈 #20676)."""
    if v.error:
        return "regerr"
    if launchgate.is_far(v.reason):
        return "far"
    if v.lease and not v.live:
        return "lease"
    if stop_first and any(s["busy"] for s in v.live):
        return "busy"
    return "live"


def _unstoppable(conn, iid, v):
    """`sessguard.check_start` 의 거절 `v` 가 쉬는 세션을 멈춰도 안 풀리나. 거절이 아니면 거짓이다."""
    return not v.ok and bool(v.error or v.lease or not v.live or any(s["busy"] and not design_round_done(conn, iid, s) for s in v.live))


def _stop_with_look(conn, iid, *, pick=None, wait_s=None, sleep=None, clock=None):
    """`_stop_for_manual` 의 알맹이 — (정지했나, 못 한 사유, look). look 은 못 했을 때 머리 줄로 실을 까닭
    (`_guard_look` 의 넷 또는 정지 실패 `stopfail`)이고, 했으면 멈춘 세션이 있을 때 `stopped`, 멈출 것이 없었으면
    빈 값이다(한 번 누름이 정지 뒤 프리플라이트를 다시 잴지 가른다). `pick` 은 사람이 고른 PC 다(`dispatch.pick_pc`)."""
    v = sessguard.check_start(conn, iid, there=None, pick=pick)
    if v.ok:
        return True, "", ""
    # 계획 승인 뒤 턴을 끝낸 설계 회차는 등록부가 쉬는 중이 아니어도 쉬는 세션처럼 멈춘다(이슈 #1537) — 판정은 서버가 다시 잰다
    if _unstoppable(conn, iid, v):
        return False, v.reason, _guard_look(v, stop_first=True)
    try:                        # 다른 PC 때문에 어차피 못 띄울 이슈면 하나도 멈추지 않는다(이슈 #20676)
        rows = sessguard.registry_rows()
        away = sessguard.stop_elsewhere(conn, iid, rows, v.live)[1] or sessguard.start_elsewhere(conn, iid, rows, None, pick=pick)[1]
    except sessguard.RegistryError as e:
        return False, f"세션 레지스트리를 못 읽었다 — {e}", "regerr"
    if away:
        return False, away, "far"
    for s in v.live:
        ok, why = sessguard.stop_confirm(s["bg"], wait_s=wait_s, sleep=sleep, clock=clock)
        if not ok:
            return False, f"{s['bg']} 을 멈추지 못했다 — {why}", "stopfail"
    after = sessguard.check_start(conn, iid, there=None, pick=pick, over={s["bg"] for s in v.live})     # 막 띄운 것을 멈추면 목록에 없다
    if not after.ok:
        return False, after.reason, _guard_look(after, stop_first=True)
    try:
        tracker.add_log(conn, iid, "[정지 후 발사] 사람이 「정지 후 발사」 — "
                                   f"{', '.join(s['bg'] for s in v.live)}")
    except sqlite3.Error:
        # 흔적일 뿐이고 정지는 끝났다 — 바깥 `_db_fail` 의 「아무것도 바뀌지 않았다」는 거짓말이 된다
        pass
    return True, "", "stopped"


def _guard_page(iid, row, form, v, origin=None, note=""):
    """수동 발사 거절 화면(이슈 #841 spec 9.2) — `v` 는 `sessguard.check_start` 의 판정이다.

    프리플라이트와 달리 경고가 아니라 거절이라 「그래도 띄우기」가 없다 — 한 이슈에 세션은 하나다
    (옛 경고는 `pf_force` 로 지나갔고 쉬는 세션 위로 둘째 세션이 떴다, #691). 카드는 판정에 따라
    하나다. 조회 실패는 「세션 목록을 못 읽었다」, 열린 인계 잠금은 「인계 중」(둘 다 단추 없음),
    산 세션이 있으면 세션마다 한 줄(쉬는 중·일하는 중)과 「그 세션에 말 걸기」다. 「멈추고 다시
    띄우기」는 산 세션이 모두 쉬는 중이고 잠금이 없을 때만 낸다 — 같은 폼 값에 `stop_first=1` 을 실어
    다시 보내고 `pf_force` 는 안 싣는다(프리플라이트는 정지 뒤 한 번 더 탄다). `note` 는 정지가
    안 먹은 사유로 맨 위에 경고로 얹는다. `origin` 은 프리플라이트와 같은 다섯 값(재제출 주소·
    돌아갈 곳·라벨·켜질 탭·제목 명사) — 인박스 문의 발사는 자기 주소로 되돌아온다. `row` 는
    `_preflight_page` 와 인자 꼴을 맞춘 자리다.

    한 번 누름(`quick=1`, 이슈 #1487)은 이 화면을 그리지 않고 그 이슈 머리 줄로 302 한다(`_quick_launch`). 그 길의
    「멈추고 다시 띄우기」는 정지 **앞에서** 경고를 한 번 재서 그려지지 않은 경고가 있으면 멈추지 않고, 정지 뒤 띄우기
    직전에 다시 잰다(builder check 3) — 이 화면의 단추처럼 정지 뒤에만 재지 않는다."""
    act, back_href, back_label, active, noun = origin or _issue_origin(iid)

    def card(title, body, pill=""):
        return ('<div class="card"><div class="card-head">'
                f'<span class="card-title">{ui.esc(title)}</span>{pill}</div>{body}</div>')

    cards = ""
    if note:
        cards += ui.alert("멈추고 다시 띄우지 못했다", note, "아무것도 띄우지 않았다")
    if v.error:
        cards += card("세션 목록을 못 읽었다 — 아무것도 띄우지 않았다",
                      f'<p class="meta">{ui.esc(v.reason)}</p>')
    elif v.live:
        far = launchgate.is_far(v.reason)           # 그 PC 가 닿지 않아 말도 못 걸고 못 멈춘다(이슈 #20676) — 까닭만 보인다
        rows = "".join(
            '<div class="row"><div class="row-main"><div class="row-detail">'
            f'{ui.esc(s["bg"])} — {ui.esc(s["pc"]) + " · " if s.get("pc") else ""}{"일하는 중" if s["busy"] else "쉬는 중"}'
            '</div></div></div>' for s in v.live)
        body = ((f'<p class="meta">{ui.esc(v.reason)}</p>' if far else
                 '<p class="meta">한 이슈에 세션은 하나다 — 그 세션에 말을 걸거나, '
                 '쉬는 중이면 멈추고 새로 띄워라</p>') + rows
                + '<p class="meta">'
                  f'<a href="{ui.base()}/issues/{iid}/talk">'
                  f'{ui.icon("chat")} {"그 세션의 대화 보기" if far else "그 세션에 말 걸기"}</a></p>')
        if not far and not v.lease and not any(s["busy"] for s in v.live):
            resubmit = _resubmit(form)
            body += (f'<form action="{ui.addr(ui.esc(act))}" method="post" style="margin:0">'
                     + ui.hidden("token", _f(form, "token")) + resubmit
                     + ui.hidden("stop_first", "1")
                     + '<div class="btns end"><button type="submit" class="btn sm danger">'
                       f'{ui.icon("restart_alt")} {ui.esc(at_pc("멈추고 다시 띄우기", _form_pc(form) or v.live[0].get("pc")))}</button></div></form>')
        cards += card("이 이슈에 산 세션이 있다", body, ui.pill("warn", f"{len(v.live)}건"))
    elif v.lease:
        cards += card("인계 중", f'<p class="meta">{ui.esc(v.reason)}</p>')
    elif v.reason:
        # 위 셋에 들지 않는 거절 — 사유 한 줄뿐이다.
        cards += card("띄우기를 막았다 — 아무것도 띄우지 않았다", f'<p class="meta">{ui.esc(v.reason)}</p>')
    cards += _back_card(iid, back_href, back_label)
    return ui.page(f"{noun} #{iid} 발사 거절", cards, active=active)


# 한 번 누름이 거절·실패를 머리 줄로 돌려보낼 때 남기는 로그 머리와 꼬리(이슈 #1487 결정 19). 머리 줄(덩이 2)이 이 머리로
# 실패 줄을 찾고, 꼬리로 「그래도 띄우기」 낮춤을 가른다.
LAUNCH_FAIL_HEAD = "[띄우기 실패]"
LAUNCH_MAYBE_TAIL = " · 떠 있을 수도 있다"
# 다른 PC 에 시킨 뒤 끊겨 떴는지 모르는 띄우기 — 실패가 아니다. 정산이 끝내 모를 때 `batch.settle_asks` 가 남기는 머리와 같다(이슈 #20676).
LAUNCH_UNSURE_HEAD = "[띄웠는지 모름]"
LAUNCH_UNSURE_VERB = "띄우기를 확정하지 못했다"
# 그 모름을 정산이 푼 줄의 머리 — 떴다와 안 떴다. 머리 줄은 이보다 앞선 모름을 더 말하지 않는다(`next_view._fail_entry`).
LAUNCH_LATE_HEAD, LAUNCH_NOT_HEAD = "[늦게 확인]", "[안 떴음 확인]"
# 사람 글 때문에 띄웠다는 기록 줄 머리(이슈 #20161 판 2) — `issue-launch --src-mid <mid>` 가 성공하면 `[요청으로 띄움] 대화 <mid>`
# 한 줄을 그 행의 `src_mid` 와 함께 남긴다. 짝 값이 없으면 줄도 없다(성공한 띄우기는 원래 기록 줄을 안 남긴다).
LAUNCH_REQ_HEAD = "[요청으로 띄움]"
# 사람이 바란 일을 `issue-new --now` 로 띄우다 실패한 줄(이슈 #20432) — `next_view.AUTO_MISS_HEADS`·`pan_check.LAUNCH_MISS_HEADS` 에도 있다.
ASKED_FAIL_HEAD = "[요청 발사 실패]"
# 아직 안 뜬 줄(자리·계정 여유 대기, `--now` 되풀이 거절)
ASKED_HEAD = "[요청 발사]"
# 발사 자리 거절(`repos.NoLaunchRepo`)의 실패 줄 머리 — 머리 줄 실패 줄이 이 머리로 고칠 자리 안내를 붙인다
NO_PLACE_REASON = "띄울 자리가 없다"
# 한 번 누름이 머리 줄로 실어 보내는 까닭 값(`look=`) — 렌더 한 번에만 쓰는 쿼리이고 저장하지 않는다.
LOOKS = ("live", "busy", "pf", "notnext", "lease", "regerr", "stopfail", "taken", "far", "queued")
QUEUED_TEXT = "API 자리가 나면 관제소가 고른 그대로 띄운다"        # 자리가 없어 줄에 세운 띄우기의 답(`_wait_slot`)
_PF_WORDS = {"unreach": "닿지 않는 자원", "blocked": "선행 미완"}


class LaunchResult(NamedTuple):
    """`_launch_once`·`_launch_core` 의 답 — `kind` 는 `ok`(떴다), `fail`(시도했는데 실패), `refuse`(띄우기 앞에서
    거절, 아무것도 안 떴다), `taken`(다른 띄우기가 먼저 잡았다, 아무것도 안 떴다) 넷이다. API 자리가 없으면 `_launch_once` 는 `full`(아무것도 안
    떴다, `reason` 은 그 까닭), 그것을 줄에 세운 `_launch_or_wait` 는 `queued` 를 낸다(이슈 #20731). `_quick_launch` 만 `confirm`(접이 제출이 그려지지 않은 경고를 만나 띄우지
    않았다 — `html` 은 고친 값을 되싣는 발사 전 확인 화면)을 낸다. `bg` 는 뜬 세션 id8, `code` 는 옛
    화면 길의 상태 코드, `reason` 은 로그 한 줄에 실을 사유, `maybe` 는 세션이 떠 있을 수도 있는 실패, `html` 은
    옛 화면 길이 `_back_card` 앞에 놓는 알림 상자다."""
    kind: str
    bg: str = ""
    code: int = 200
    reason: str = ""
    maybe: bool = False
    html: str = ""
    unsure: bool = False   # 다른 PC 에 시켰고 답을 못 받았다(`errand.Unsure`) — 기록 머리가 `LAUNCH_UNSURE_HEAD` 다
    pc: bool = False       # 띄울 PC 때문에 거절했다(닿지 않는다, 어디인지 못 읽었다) — 다른 폴더를 골라도 안 풀린다


def _one_line(text, limit=200):
    return " ".join((text or "").split())[:limit]


def _launch_exc(e):
    """발사가 던진 예외 → 화면과 기록에 남길 글. `subprocess` 예외의 글은 명령줄 전체라(라벨에 발사문의 낱말, 뒤에 발사문 base64) 쓰지
    않는다 — 일반 대화의 발사문은 사람의 첫 글로 시작해 비밀값이 그대로 남는다(이슈 #20544). 그 밖의 예외는 명령 인자를 안 싣는다."""
    if isinstance(e, errand.Unsure):
        return e.reason
    if isinstance(e, subprocess.TimeoutExpired):
        return f"발사 명령이 {e.timeout:g}초 안에 답하지 않았다"
    if isinstance(e, subprocess.SubprocessError):
        return f"발사 명령이 실패했다({e.__class__.__name__})"
    return str(e) or e.__class__.__name__


def _place(conn, iid, pick=None, kind="launch"):
    """(세션을 띄울 폴더, 띄울 PC, None) — 그 저장소에서 못 띄우거나 그 PC 가 닿지 않으면 ("", "", 거절 `LaunchResult`). `pick` 은 사람이 고른
    PC 다. 쉬는 세션을 멈추고 띄우는 길은 멈추기 **전에** 이것을 부른다 — 멈춘 뒤 거절하면 세션만 잃는다(이슈 #20028)."""
    try:
        return *dispatch.launch_place(conn, iid, pc=pick, kind=kind), None
    except repos.NoLaunchRepo as e:
        return "", "", LaunchResult("refuse", code=409, html=_no_place_alert(e), pc=isinstance(e, (repos.FarUnready, repos.PcUnread)),
                                    reason=f"{NO_PLACE_REASON} — {_one_line(str(e) or e.__class__.__name__)}")


def _before_stop(conn, iid, pick=None):
    """「멈추고 다시 띄우기」가 세션을 멈추기 **전에** 묻는 거절 `LaunchResult`, 띄울 수 있으면 None — 발사 자리(`_place`)와
    구동기(이슈 #20632)다. 어느 쪽이든 멈춘 뒤에 거절하면 세션만 잃는다."""
    refused = _place(conn, iid, pick)[2]
    if refused is not None:
        return refused
    why = driver.refusal(conn, iid)
    if not why:
        return None
    return LaunchResult("fail", code=502, reason=f"띄우지 못했다 — {_one_line(why)}",
                        html=ui.alert("발사 실패", why, "세션은 멈추지 않았다"))


# 사람 손 발사가 지금 도는 이슈 번호 — 이슈마다 하나다(이슈 #20619). 산 세션 가드(`sessguard.check_start`)는 등록부에 선 세션만 봐서
# 발사 명령이 도는 최대 20초 동안 둘째 누름을 못 막는다. 콘솔이 다시 뜨면 비므로 끊긴 발사가 다음 누름을 막지 않는다. 다만 열린 이슈는 `_launch_once` 가 발사 앞에서
# 진행에 올려 두어, 그 사이 콘솔이 죽으면 세션 없는 진행으로 남는다. 시작할 때 자동으로 풀지 않는다 — 사람이 손으로 옮긴 진행이나
# 떴는데 기록을 못 남긴 세션과 못 가려 두 번 띄울 수 있다. 그런 이슈는 목록이 멈춤으로 세우고(`flow` 의 `idle_doing`) 사람이 다시 띄운다.
_LAUNCHING, _LAUNCHING_LOCK = set(), threading.Lock()


def _launch_taken(detail="같은 이슈를 띄우는 일이 이미 돌고 있거나 그 사이 상태가 바뀌었다"):
    """선점에 진 띄우기의 답 — 아무것도 띄우지 않았고 이슈도 안 바꿨다. 한 번 누름은 `look=taken` 으로 머리 줄에 간다."""
    return LaunchResult("taken", code=409, reason=f"띄우지 않았다 — {_one_line(detail)}",
                        html=ui.alert("그 사이 다른 띄우기가 먼저 잡았다", detail,
                                      "이번 누름은 아무것도 띄우지 않았다 — 이슈를 다시 열어 세션이 떴는지 확인해라"))


def launching(iid):
    """이 이슈를 사람 손 발사가 지금 띄우는 중인가(이 콘솔 안)."""
    with _LAUNCHING_LOCK:
        return int(iid) in _LAUNCHING


@_with_model
def _launch_once(conn, iid, row, opts, prompt, *, relay_ok=False, core=None):
    """사람이 누른 띄우기 한 번 — 이슈를 선점하고 `_launch_core` 를 부른다(이슈 #20619). 먼저 잡은 발사가 있으면 `taken`(409)이다.

    선점은 두 겹이다. 콘솔 안의 겹친 누름은 `_LAUNCHING` 이 상태와 상관없이 막는다 — 진행 중인 이슈의 다시 띄우기는 상태로 못
    가른다. 열린 이슈는 승인 대기열 발사(`launch_ready_now`)와 같은 조건부 쓰기로 발사 앞에서 진행에 올린다 — 콘솔 밖의 tick 이
    같은 이슈를 집지 않게. 보류와 완료는 상태로 선점하지 않는다: 되돌릴 때 보류·닫힘 사건이 다시 남고, tick 은 그 둘을 안 집는다.

    선점한 뒤 산 세션 가드를 한 번 더 잰다 — 부른 쪽의 가드와 여기 사이(프리플라이트가 몇 초 걸린다)에 앞 발사가 끝났을 수 있다.
    안 뜬 발사(거절·실패·예외)는 선점을 푼다. 세션이 떴는데 기록만 못 했으면(`bg` 가 있다) 진행으로 둔다.

    API 자리가 없으면 `full` 이다(이슈 #20731) — 띄우기 앞에서 묻고, 물은 뒤 다른 띄우기가 마지막 자리를 잡아 진 것도 같다. 줄에 세우는 것은
    부르는 쪽이다(`_launch_or_wait`).

    `relay_ok` 는 대화에서 보낸 글이 띄우는 새 회차(`newround`, 이슈 #20808)의 것이다 — 제 표식에 막히지 않는다. `core` 는 그 일의 주입 자리다."""
    def full(res):
        return LaunchResult("full", reason=_slot_why(res.reason)) if res.kind == "fail" and not res.maybe and driver.is_full(res.reason) else res
    key, core = int(iid), core or _launch_core
    with _LAUNCHING_LOCK:
        if key in _LAUNCHING:
            return _launch_taken()
        _LAUNCHING.add(key)
    try:
        guard = sessguard.check_start(conn, iid, there=None, pick=opts.get("pc"), relay_ok=relay_ok)
        if not guard.ok:
            return _launch_taken(guard.reason)
        if held := launchgate.slot_block(conn, "hand", iid=iid):
            return LaunchResult("full", reason=held)
        if row["state"] != "open":
            return full(core(conn, iid, row, opts, prompt))
        rounds = len(tracker.sessions_for(conn, iid))
        if not tracker.update(conn, iid, state="doing", expect={"state": "open"}):
            return _launch_taken()
        res = None
        try:
            res = core(conn, iid, row, opts, prompt)
            return full(res)
        finally:
            if res is None or not res.bg:
                _unclaim_open(conn, iid, row, rounds)
    finally:
        with _LAUNCHING_LOCK:
            _LAUNCHING.discard(key)


def _unclaim_open(conn, iid, row, rounds):
    """`_launch_once` 의 열림 선점 되돌리기 — 진행을 열림으로 돌리고 선점이 박은 첫 착수 시각도 지운다. 세션 행이 늘었으면(`rounds` 는
    선점 전 수) 뜬 것이라 두고, 그새 남이 바꾼 상태도 안 덮는다. sqlite 오류는 삼킨다 — 화면은 발사 실패를 말해야 한다."""
    try:
        if conn.in_transaction:
            conn.rollback()
        if (len(tracker.sessions_for(conn, iid)) <= rounds
                and tracker.update(conn, iid, state="open", expect={"state": "doing"}) and not row.get("started_at")):
            conn.execute("UPDATE issue SET started_at=NULL WHERE id=? AND state='open'", (iid,))
            conn.commit()
    except sqlite3.Error as e:
        print(f"[띄우기 선점] #{iid} 을 열림으로 못 되돌렸다: {e!r}", file=sys.stderr, flush=True)


def _slot_why(text):
    """발사 출력에서 자리가 없다는 까닭만 — 앞에 다른 말이 붙는다(`driver.is_full`)."""
    return text[text.index(driver.FULL_HEAD):].strip()


@_with_model
def _launch_or_wait(conn, iid, row, opts, prompt):
    """사람이 누른 띄우기 한 번(`_launch_once`). API 자리가 없으면 줄에 세운다(`_wait_slot`)."""
    res = _launch_once(conn, iid, row, opts, prompt)
    return _wait_slot(conn, iid, opts, prompt, res.reason) if res.kind == "full" else res


def _no_line(conn, row):
    """줄(`batch.resume_on_acct`)이 이 이슈를 안 집을 까닭, 집으면 빈 글 — 세우면 영영 안 뜬다. 일반 대화는 열어 둔 사람이 다시 보낸다."""
    iid = row["id"]
    return ("닫힌 이슈는" if row["state"] == "done" else "요건은" if row["is_req"] else "일반 대화는" if tracker.is_chat(row)
            else "담당이 비어 있는 팀 이슈는" if tracker.unassigned_team(conn, iid)
            else "담당이 내가 아닌 팀 이슈는" if not tracker.is_mine(conn, iid)
            else "팀 이슈를 저절로 띄우지 않는 관제소에서는" if not tracker.team_auto_here(conn, iid) else "")


def _wait_slot(conn, iid, opts, prompt, held, *, stop_first=False):
    """API 자리가 없어(`held`) 못 뜬 사람의 띄우기를 줄에 세운다(이슈 #20731) → `queued`, 줄이 안 집을 이슈거나 못 적었으면 까닭을 든 `fail`.

    고른 것(`opts`)과 고친 발사문을 사건의 `press` 에 적고 `launch_queued` 가 그대로 띄운다. 안 고친 발사문은 안 적는다 — 뜰 때 다시 그려 그사이의
    기록을 싣는다. 이미 줄에 있으면 값만 갈고 제자리를 지킨다(`_park_acct`). `stop_first` 는 쉬는 세션을 뜰 때 멈춘다는 뜻이다.
    모델은 구동기가 받는 이름(`driver.fit`)으로, 구동기는 지금 고른 것으로 적는다 — 기다리는 사이 설정이 바뀌어도 누를 때 뜰 것이 뜬다. `stood` 는
    누를 때 이미 서 있던 막힘이다. 보류와 「사람이 띄울 판」은 아래에서 풀리니 줄에 선 뒤 서 있으면 새것이고, 보관은 안 풀려 적어 둔다.
    누른 순간 발사 성공 때(`_mark_doing`)와 같이 보류와 「사람이 띄울 판」 표식, 다른 대기를 푼다. 남으면 줄에 선 것이 화면에 안 보이거나 다른 길이
    고른 것과 다르게 띄운다."""
    def no(why):
        return LaunchResult("fail", code=409, reason=f"{held}. {why}", html=ui.alert("띄우지 않았다", held, why))
    row = tracker.get(conn, iid)
    if why := _no_line(conn, row):
        return no(f"{why} 자리를 기다리게 할 수 없다. 자리가 난 뒤 다시 누른다")
    kept, name, swap = {k: v for k, v in opts.items() if k in _PRESS_OPTS}, "", ""
    with contextlib.suppress(driver.Refused, driver.DriverError):       # 못 고르면 고른 값 그대로 두고, 뜰 때 구동기가 까닭을 말한다
        name = driver.pick(conn, opts["model"] or "-", iid)
        asked = None if opts["model"] == "-" else opts["model"]
        kept["model"] = driver.fit(name, asked, None)[0] or opts["model"]
        swap = dispatch.swapped(name, (asked, None), (kept["model"], None), iid)[1]
    if _park_acct(conn, iid, held, {
            "by": "hand", "why": "사람이 누른 띄우기", "last": {"model": kept["model"], "effort": opts["effort"], "origin": "launch"},
            "use_preset": False, "stood": {k: v for k, v in launchgate.standing(conn, row).items() if k == "arch"},
            "press": {"opts": kept, "prompt": prompt if opts.get("edited") else "", "stop_first": bool(stop_first), "driver": name, "swap": swap, "at": tracker._now(),
                      "user": tracker.src_user_now(), "mid": tracker.src_mid_now()}}) is None:
        return no("줄에 세우지 못했다. 잠시 뒤 다시 누른다")
    try:
        if row["state"] == "hold":
            tracker.update(conn, iid, state="open", expect={"state": "hold"})
        for tag in (tracker.NO_LAUNCH_TAG, tracker.WAIT_SLOT_TAG):
            tracker.claim_issue_tag(conn, iid, tag)
        farwait.no_launch(conn, iid, "사람이 띄우기를 눌러")
        disposition.release_by_hand(conn, iid)
        if disposition.by_hand():
            tracker.set_asker(conn, iid, "me", line=tracker.ASKER_HAND_LINE)
    except sqlite3.Error as e:          # 줄에는 섰다. 남은 보류나 표식은 다음 차례가 누른 뒤의 것으로 보고 줄에서 뺀다(`queued_gone`)
        print(f"[API 자리 대기] #{iid} 의 표식을 못 풀었다: {e!r}", file=sys.stderr, flush=True)
    return LaunchResult("queued", reason=QUEUED_TEXT)


def _late_answers(conn, iid, press):
    """줄에 세울 때 고친 발사문(`press`) — 그 뒤에 결정이나 팀원 요청의 답이 왔으면 그렇다는 한 줄을 붙인다. 고친 글은 다시 그리지 않아 답이 안 실린다."""
    prompt, at = press["prompt"], press.get("at") or ""
    late = at and (conn.execute("SELECT 1 FROM issue_decision WHERE issue_id=? AND state='answered' AND answered_at>=? LIMIT 1", (iid, at)).fetchone()
                   or conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND at>=? AND text LIKE '[팀원 요청 #%' LIMIT 1", (iid, at)).fetchone())
    return f"{prompt.rstrip()}\n\n이 발사문을 적은 뒤에 이 이슈에 답이 왔다. #{iid} 의 결정과 로그에서 그 답을 먼저 읽는다." if late else prompt


def queued_press(conn, row):
    """사람이 API 자리를 기다리는 줄에 세운 이슈면 그때 고른 것(`_wait_slot` 의 `press`), 아니면 None. 표식이 없는 이슈에는 SQL 이 없다."""
    if not row or tracker.WAIT_API_TAG not in (row["tags"] or "").split(","):
        return None
    got = conn.execute("SELECT detail FROM session_event WHERE issue_id=? AND kind=? ORDER BY id DESC LIMIT 1", (row["id"], ACCT_WAIT_EV)).fetchone()
    try:
        return json.loads(got[0]).get("press") if got else None
    except (ValueError, AttributeError):
        return None


_PRESS_OPTS = ("model", "effort", "ctx_max", "notify", "skip_perms", "perm_mode", "mode", "record_mode", "pc")


QUEUED_OFF_HEAD = "[API 자리 재개 안 함]"


def queued_gone(conn, row, d, model=None):
    """줄에 선 사람의 띄우기(누름, 코드 코멘트 — 사건 `d` 의 `by` 가 hand)를 더 기다리게 두지 않을 까닭 (열쇠, 글), 없으면 두 빈 글(이슈 #20731).
    누를 때의 구동기를 사람이 껐거나(`driver`), 누른 뒤에 보류·보관·「사람이 띄울 판」·구동기 표식의 막힘이 섰다(`launchgate.set_since`). 실리지 않은
    구동기는 끈 것이 아니라 돌아올 때까지 기다린다. `model` 은 뜰 모델이다."""
    name = (d.get("press") or {}).get("driver")
    if name and name not in driver.enabled(conn):
        return "driver", f"누를 때 고른 구동기 「{driver.LABELS.get(name, name)}」 를 그 뒤에 꺼서 띄우지 않았다"
    with driver.choosing(row["id"], model):
        return launchgate.set_since(conn, row, d.get("stood") or {})


def queued_off(conn, iid, key, why):
    """`queued_gone` 의 까닭으로 줄에서 뺀 것을 적는다. 이슈의 상태는 사람이 세운 그대로다. 사람이 이슈를 세운 것이면 로그 한 줄이고, 설정이 막은 것이면
    알린다."""
    if key == "driver":
        return press_failed(conn, iid, why)
    if key == "pin":
        tell_pin(conn, iid, why)
    else:
        tracker.add_log(conn, iid, f"{QUEUED_OFF_HEAD} 누른 뒤에 바뀌었다: {why} — 줄에서 뺐다. 띄우려면 다시 누른다")
    tracker.press_forget(conn, iid)


def press_failed(conn, iid, reason):
    """줄에 세운 누름이 뜨지 못하고 줄을 떠났다(이슈 #20731) — 바로 누른 띄우기의 실패와 같은 로그로 머리 줄에 세우고, 누른 사람이 화면에 없으니 한 번 알린다.
    `reason` 은 까닭이거나 `launch_queued` 의 실패 줄이다."""
    reason = reason.removeprefix("launch-failed:").strip()
    maybe = reason.endswith(LAUNCH_MAYBE_TAIL)
    reason = _one_line(reason.removesuffix(LAUNCH_MAYBE_TAIL))
    _log_launch_fail(conn, iid, reason, maybe=maybe)
    try:
        tracker.press_forget(conn, iid)
        row = tracker.get(conn, iid)
        notify.emit("launch_blocked", f"⛔ 띄우기 실패: #{iid} {row['title'] if row else ''}",
                    body=f"API 자리를 기다리던 띄우기가 뜨지 못했다. {reason}" + (LAUNCH_MAYBE_TAIL if maybe else ""),
                    url=f"{OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, tags=["no_entry"], lane="alert",
                    about="", gist=f"#{iid} 을 누른 띄우기가 뜨지 못했다 — {reason}")
    except Exception:  # noqa: BLE001 — 알림이 발사 결과를 바꾸면 안 된다
        pass


def launch_queued(conn, iid, d):
    """줄에 세운 사람의 띄우기(`_wait_slot` 의 값 `d`)를 고른 그대로 띄운다 → 발사 줄(`_auto_launch` 와 같은 꼴). 또 자리에서 지거나 서버가 쉬면
    `launch-held` 줄이고, 줄에 되돌리는 것과 실패를 알리는 것(`press_failed`)은 부르는 쪽(`batch.resume_on_acct`)이다. 누를 때 고른 구동기로만 뜬다.
    경고(닿지 않는 자원, 선행 미완)는 누를 때 보았으니 다시 재지 않는다."""
    row, press = tracker.get(conn, iid), d["press"]
    opts = press["opts"]
    if held := _migrate_hold_line(row):
        return held
    if not _launch_ok("model", opts["model"], conn):
        return f"launch-failed: 고른 모델 {opts['model']} 을 지금 못 쓴다"
    mid = tracker.src_mid_now()
    try:
        tracker.set_src_mid(press.get("mid") or "")
        # 누를 때의 출처는 그때 확인했다 — 사람이 누른 것으로 띄운다
        with (tracker.src_user_scope(press.get("user")), tracker.hand_press(preview=True),
              driver.requiring(press.get("driver"), may_pin=False)):
            if why := driver.paused(conn, iid, opts["model"]):
                return launchgate.held_line(why)
            res = _launch_queued(conn, iid, row, opts, press)
            if res.kind == "fail" and not res.maybe and (why := driver.paused(conn, iid, opts["model"])):       # 묻고 띄우는 사이에 쉬기 시작했다
                return launchgate.held_line(why)
    finally:
        tracker.set_src_mid(mid)
    if res.kind == "ok":
        _log_swap(conn, iid, press.get("swap"))
        return f"launched · {res.bg} ({d['why']})"
    if res.kind == "full":
        return launchgate.held_line(res.reason)
    if res.kind == "taken" or res.pc:           # 산 세션이나 띄울 PC 가 막았다 — 풀리면 지나간다
        return f"launch-blocked: {res.reason}"
    return f"launch-failed: {res.reason}" + (LAUNCH_MAYBE_TAIL if res.maybe else "")


@_with_model
def _launch_queued(conn, iid, row, opts, press):
    if press.get("stop_first"):
        if refused := _before_stop(conn, iid, opts.get("pc")):
            return refused
        if held := launchgate.slot_block(conn, "hand", iid=iid):
            return LaunchResult("full", reason=held)
        stopped, why, _look = _stop_with_look(conn, iid, pick=opts.get("pc"))
        if not stopped:
            return _launch_taken(why)
    return _launch_once(conn, iid, row, opts, _late_answers(conn, iid, press) if press.get("prompt") else session_prompt(row, opts["mode"]))


@_with_model
def _wait_before_stop(conn, iid, row, opts, prompt):
    """「멈추고 다시 띄우기」가 세션을 멈추기 앞에서 묻는다 — 멈춰도 API 자리가 안 나면 세션을 그대로 두고 줄에 세운 답, 아니면 None. 멈출 수 없는
    세션이면 None 이다: 멈추는 쪽(`_stop_with_look`)이 그 까닭으로 거절한다."""
    held = launchgate.slot_block(conn, "hand", iid=iid)
    if not held or _unstoppable(conn, iid, sessguard.check_start(conn, iid, there=None, pick=opts.get("pc"))):
        return None
    return _wait_slot(conn, iid, opts, prompt, held, stop_first=True)


@_with_model
def _launch_core(conn, iid, row, opts, prompt):
    """사람이 누른 띄우기의 알맹이 — 가드·프리플라이트를 지난 뒤 세션 행 기록까지(이슈 #1487 빈칸 3).

    `handle_session_launch` 의 옛 갈래·한 번 누름 갈래(`_quick_launch`)와 세션 화면 「다시 띄우기」
    (`sessionlist.handle_launch`)가 선점(`_launch_once`)을 거쳐 같이 부른다. `opts` 는 이미 검증한 칸이다 — `model`·`effort`(목록 안)·
    `ctx_max`·`notify`·`skip_perms`(0/1)·`perm_mode`(`""` 은 지정 안 함)·`mode`·`place`(발사 자리의 갈래, `dispatch.launch_place` 의 `kind`). `prompt` 는 머리말·꼬리 앞의
    발사문이고, 여기서 마킹 머리말(`inbox.mark_preamble`)과 예산·인계 꼬리(`followup_block`)를 붙인다.

    기록은 사람 발사다 — `add_session` 의 `auto` 가 아니고, `_mark_doing` 은 손 발사 규칙(보류를 덮고 「사람이
    띄울 판」 표식을 뗀다)이다. 뜨면 이슈에 방향을 적는다(`_record_mode`) — 사람이 골랐거나
    고르는 차례가 낸 값(`opts["record_mode"]`)이고, 그 칸이 없으면 부른 코드가 방향을 못박은 발사라 그 상수 대신 자동 차례
    (`launchmode.auto`)의 값을 적는다. 못박은 값이나 권한 모드로 내린 값이 적히면 다음 회차와 머지 막이가 사람이 안 고른 방향을
    따른다(이슈 #20611). `auto_next` 는 0 으로 박힌다(이슈 #1481). 답은 `LaunchResult` 이고 화면 꼴은
    부른 쪽이 정한다. 발사 자리 거절·무인 실행 거절은 `run_claude` 앞이라 `refuse`(아무것도 안 떴다), 발사가 실패로
    돌아오면 `fail` 502, 떴는지 모를 내부 실패(예외·세션 id 못 읽음·기록 실패)는 `maybe` 가 선다.

    `run_claude` 앞의 DB 읽기 실패(`sqlite3.Error`)는 올린다 — 부른 쪽의 `_db_fail`(「아무것도 바뀌지 않았다」)이
    맞는 자리다. conn 은 `run_claude`(최대 20초) 동안에도 열어 둔다(`handle_session_launch` 머리말)."""
    mark = sessguard.launch_mark(conn, iid)
    model, effort = opts["model"], opts["effort"]
    ctx_max, notify_flag = opts["ctx_max"], 1 if opts.get("notify") else 0
    perm_mode = opts.get("perm_mode") or ""
    skip_perms = 0 if perm_mode else (1 if opts.get("skip_perms") else 0)
    mode = opts.get("mode") or "do"
    record_mode = opts.get("record_mode") or (launchmode.auto(conn, row) if launchmode.takes_mode(row) else "")
    auto_next = 0   # 칸을 걷었다(이슈 #1481) — 넘기는 세 길은 이 값을 안 본다
    # 예산·인계 지침은 발사 시점에 덧붙인다 — textarea 기본값에 박으면
    # 옵션(ctx/auto)을 바꿔도 본문이 옛 값을 말한다(옵션이 SOT).
    # 화면 마킹 묶음에서 나온 이슈(이슈 #1120)는 맨 앞에 「마크마다 capture shot
    # 으로 자리를 찍어라」 한 줄이 선다 — 인박스 첫 발사든 이슈 화면 재발사든 같다.
    pre = inbox.mark_preamble(row)
    if pre and not prompt.startswith(pre):
        prompt = pre + prompt
    nxt = _next_open_pan(conn, iid)
    prompt += followup_block(iid, ctx_max, auto_next,
                             next_pan=nxt["id"] if nxt else None,
                             next_wait=_next_pan_wait(conn, nxt, iid),
                             perm_mode=perm_mode,
                             scope=prompt_scope(row),
                             scope_above=has_scope(prompt),   # 이슈 #1674 — 자동 발사 자리와 같다
                             mode=_tail_mode(row, mode), spawned=_is_spawned(row),
                             fragment_of=coord.parent_coord(conn, iid, row),
                             ledger=_ledger_block(row))
    seq = f"i{iid}x{len(tracker.sessions_for(conn, iid)) + 1}"
    # 발사 자리 거절은 `run_claude` 앞이다 — 아무것도 안 떴다. 「떠 있을 수도 있다」로 흘리지 않는다.
    pick = opts.get("pc")
    launch_dir, pc, refused = _place(conn, iid, pick, opts.get("place") or "launch")
    if refused is not None:
        return refused
    pc_why = _spot_why(conn, iid, pc, pick)
    import pcmove       # 함수 안 — `session_prompt` 와 같다
    prompt = pcmove.note_at(row, prompt, pc)
    prompt += _side_run_line(conn, iid, _tail_mode(row, launchmode.with_perm(mode, perm_mode)), model, pc)
    # 이름은 발사 `try` 앞에서 짓는다 — DB 조회 실패를 「떠 있을 수도 있다」로 흘리지 않는다.
    display = _session_display(conn, iid, row["title"])
    began = tracker._now()
    try:
        road = _road(pc, row, ctx_max=ctx_max, notify=notify_flag, mode=record_mode, pc_why=pc_why)
        held, res = sessguard.launch_alone(conn, iid, lambda: dispatch.run_claude(
            prompt, seq,
            cwd=launch_dir,
            model=None if model == "-" else model, once=False,
            display=display,
            effort=None if effort == "-" else effort,
            skip_perms=bool(skip_perms), perm_mode=perm_mode or None, issue_id=iid, ctx_max=_cut_pct(row, ctx_max),
            **road), mark=mark)
        if held:
            return _launch_taken(held)
        name, rc, out = res
    except Exception as e:  # noqa: BLE001 — 떴는지 알 수 없는 상태를 그대로 말한다
        detail = _launch_exc(e)
        return LaunchResult("fail", code=500, maybe=True, unsure=isinstance(e, errand.Unsure),
                            reason=f"{LAUNCH_UNSURE_VERB} — {_one_line(detail)}",
                            html=ui.alert("발사를 확정하지 못했다", detail,
                                          "세션이 떠 있을 수도 있다 — " + (
                                              "다시 이어지면 관제소가 확인한다. 그때까지 이 이슈는 새로 안 뜬다" if isinstance(e, errand.Unsure)
                                              else "시스템 탭 세션 목록에서 확인해라")))
    if rc != 0:
        return LaunchResult("fail", code=502,
                            reason=f"띄우지 못했다(rc={rc}) — {_one_line(out) or '출력 없음'}",
                            html=ui.alert("발사 실패", out or f"rc={rc}", "자리가 난 뒤 다시 누른다" if driver.is_full(out)
                                          else "세션은 뜨지 않았다 — 까닭이 풀리면 다시 띄운다" if driver.refusal(conn, iid)
                                          else "ssh·wrapper 상태를 확인해라"))
    bg_id = claude_run.parse_bg_id(out)
    if not bg_id:
        return LaunchResult("fail", code=502, maybe=True,
                            reason=f"세션 id 를 못 읽었다 — {_one_line(out) or '출력 없음'}",
                            html=ui.alert("세션 id 를 못 읽었다", out or "(출력 없음)",
                                          "세션이 떠 있을 수도 있다 — 시스템 탭에서 확인하고, "
                                          "타깃의 ~/bin/subexec-claude-run 이 최신인지 봐라"))
    used, swap_note = dispatch.replaced(res)
    model, effort = used.get("model", model), used.get("effort", effort)
    _record_mode(conn, iid, record_mode)
    # 상태 전이는 add_session **앞**이다(이슈 #130 3항) — 기록이
    # 실패해도 세션은 이미 떠 있으니, 상태만이라도 사실을 말해야 한다.
    _mark_doing(conn, iid, row)
    try:
        tracker.add_session(conn, iid, name, "" if pc else _resolve_sid(bg_id), bg_id, once=bool(road),
                            auto_next=auto_next, ctx_max=ctx_max,
                            model=model, effort=effort,
                            skip_perms=skip_perms,
                            perm_mode=perm_mode,
                            notify=notify_flag, pc=pc or sessguard.row_pc(bg=bg_id))
    except sqlite3.Error as e:
        detail = str(e) or e.__class__.__name__
        _covered(conn, iid, began, undo=True)
        return LaunchResult("fail", bg=bg_id, code=500, maybe=True,
                            reason=f"세션 {bg_id} 은 떴는데 기록하지 못했다 — {_one_line(detail)}",
                            html=ui.alert("세션은 떴는데 기록하지 못했다", detail,
                                          "세션 목록(/sessions?view=rounds)에서 확인해라 — 재발사는 중복 세션을 만든다"))
    _covered(conn, iid, began)
    _log_pc(conn, iid, pc, pc_why)
    _log_swap(conn, iid, swap_note)
    mid = tracker.src_mid_now()
    if mid:
        # 짝 기록(이슈 #20161 판 2) — 사람 글 때문에 띄웠다. 쓰기 실패는 띄우기 결과를 바꾸지 않는다.
        try:
            tracker.add_log(conn, iid, f"{LAUNCH_REQ_HEAD} 대화 {mid}", src_mid=mid)
        except sqlite3.Error:
            pass
        _entrusted(conn, iid)
    keep_if_secretary(conn, iid, row, bg_id)
    if not tracker.is_chat(row):
        plainchat.launched(conn, iid)       # 이슈가 된 대화면 이 발사문이 곧 이슈 글이다(이슈 #20544)
    _adopt_parked(conn, iid, bg_id)
    _await_seen(conn, iid, pc, bg_id)
    return LaunchResult("ok", bg=bg_id)


def _await_seen(conn, iid, pc, bg):
    """다른 PC 에 띄운 세션이 산 목록에 서기를 기다리고(`dispatch.until_seen`) 회차에 빈 세션 번호를 채운다 — 회차를 적을 때는 거울이 아직 모른다.
    이 PC 에 띄웠으면 아무것도 안 한다. 못 채우면 5분 점검(`batch.fill_far_sids`)이 채운다."""
    if pc and (sid := dispatch.until_seen(pc, bg)):
        with contextlib.suppress(sqlite3.Error):
            conn.execute("UPDATE issue_session SET claude_sid=? WHERE issue_id=? AND bg_id=? AND claude_sid=''", (sid, iid, bg))
            conn.commit()


def _adopt_parked(conn, iid, bg_id):
    """새 세션으로 넘어가기(이슈 #20300)가 받아 둔 글을 막 뜬 세션이 받게 한다(`forcerelay.adopt`). 실패해도 발사 결과를 바꾸지
    않는다 — 받아 둔 글은 5분 점검이 넘긴다. 늦은 import — forcerelay 가 이 모듈을 싣는다."""
    try:
        import forcerelay
        forcerelay.adopt(conn, iid, bg_id)
    except Exception as e:  # noqa: BLE001
        print(f"[forcerelay] 받아 둔 글 넘기기를 못 띄웠다 #{iid} {bg_id}: {e!r}", file=sys.stderr, flush=True)


def launch_fail_said(text, maybe=False):
    """띄우기 실패의 까닭 → 사람이 읽을 글. 까닭이 이미 「못 했다」고 말하면 한 번만 말한다. 머리 줄 실패 줄과 누른 자리의 답이 같은 글을 쓴다."""
    verb = LAUNCH_UNSURE_VERB if maybe else "띄우지 못했다"
    return text if text.startswith(verb) else f"{verb} — {text}"


def _log_launch_fail(conn, iid, reason, maybe=False, unsure=False):
    """한 번 누름의 실패 로그 한 줄(결정 19 둘째 갈래) — `[띄우기 실패] <사유>`, 떠 있을 수도 있으면 꼬리
    「 · 떠 있을 수도 있다」. 다른 PC 에 시킨 뒤 모르는 것(unsure)은 `[띄웠는지 모름] <까닭>` 한 줄이다. 쓰기 실패는 삼킨다 — 머리 줄로 돌려보내는 일은
    그대로 한다."""
    if unsure:
        line = f"{LAUNCH_UNSURE_HEAD} {_one_line(reason.removeprefix(LAUNCH_UNSURE_VERB + ' — '))}"
    else:
        line = f"{LAUNCH_FAIL_HEAD} {_one_line(reason)}" + (LAUNCH_MAYBE_TAIL if maybe else "")
    try:
        tracker.add_log(conn, iid, line)
    except sqlite3.Error:
        pass


def _launch_loc(iid, back, *, look="", launched="", anchor=False):
    """한 번 누름의 302 목적지 — `detail_loc(iid, back)` 에 `look=`(거절 까닭)·`launched=`(뜬 bg8)를 싣고,
    거절·실패는 머리 줄 자리(`#launch`)로 간다."""
    loc = detail_loc(iid, back)
    q = [f"look={look}"] if look else []
    if launched:
        q.append(f"launched={launched}")
    if q:
        loc += ("&" if "?" in loc else "?") + "&".join(q)
    return loc + ("#launch" if (look or anchor) else "")


@_with_model
def _quick_launch(conn, iid, row, opts, prompt, *, back="/issues", stop_first=False, pf_seen="",
                  pf_force=False, fold_form=None):
    """한 번 누름의 서버 갈래 2~7(이슈 #1487 「한 번 누름 계약」) — (상태 코드, 302 목적지, `LaunchResult` 또는 None).

    이슈 상세 머리 줄 단추(`handle_session_launch` 의 `quick=1`)와 세션 화면 「다시 띄우기」(`sessionlist.handle_launch`,
    다음 회차 판정 뒤)가 같이 부른다. 옮기는 중·조정 이슈·조각 거절은 부르는 쪽 몫이다.

    - 지금 상태를 보면 아는 까닭은 띄우지 않고 머리 줄로 302 한다(`look=`, 결정 19 첫째). 산 세션은 `live`(「멈추고」
      사이 일을 다시 시작했으면 `busy`), 인계 잠금 `lease`, 등록부 조회 실패 `regerr`, 다른 PC 의 세션 `far`, 정지 실패 `stopfail`, 다른 띄우기가 먼저 잡음 `taken`,
      그려지지 않은 경고 `pf`.
    - 경고는 닿지 않는 자원·선행 미완 둘만 보고(판 짜기 권함은 안 본다), `pf_seen`(쉼표 목록)에
      없는 종류가 서면 `pf` 다. `pf_force` 는 경고를 건너뛴다(산 세션 가드는 못 건너뛴다).
    - `stop_first` 면 정지 **앞에서** 저장소와 구동기를 보고(`_before_stop` — 못 띄우면 실패 길이고 세션은 산 채다) 경고를 한 번
      잰다(builder check 3) — 그려지지 않은 경고가 있으면 멈추지 않는다. 정지한 뒤에는 띄우기 직전에 다시 재고, 거기서 새 경고가 서면 실패 길이다(세션은 이미 멈췄다).
    - 띄우다 실패하면 `[띄우기 실패]` 로그를 남기고 머리 줄(`#launch`)로 302 한다(결정 19 둘째).
    - 성공은 `detail_loc` 에 `launched=<bg8>` 다.
    - API 자리가 없으면 줄에 세우고 `look=queued` 로 302 한다(`_launch_or_wait`). 멈추고 띄우는 것이면 멈추기 앞에서 묻는다(`_wait_before_stop`).

    - `fold_form`: 「옵션 바꿔 띄우기」 접이에서 온 제출의 폼(`fold=1`). 띄우기 앞에서 그려지지 않은 경고를 만나면
      머리 줄 302 대신 그 폼 값을 되싣는 발사 전 확인 화면을 `LaunchResult("confirm", html=…)` 로 돌려준다 — 302 로
      돌아가면 접이가 처음 값으로 다시 그려져 고친 글·모델이 버려진다(리뷰 Important 1). 그 화면의 재제출은 `pf_force`
      를 싣지 않고 그린 종류를 `pf_seen` 으로, `fold=1` 과 함께 싣는다 — 그래서 화면이 열린 사이 새 종류가 서면 정지 앞
      확인이 멈추지 않고 이 화면을 다시 내고, 정지 뒤 새 경고는 다른 제출과 같이 실패 길이다(builder check 3).
    - 잰 닿지 않는 자원은 머리 줄의 120초 캐시(`next_view._UNREACH`)에도 넣는다 — 캐시가 「닿음」인 채 자원이 끊기면
      돌아간 머리 줄이 경고를 못 그려 같은 `look=pf` 를 되풀이한다(리뷰 Important 2).

    `[프리플라이트 차단]`·`[재발사 차단]` 로그와 폰 알림은 자동 길(`_auto_launch`) 몫이라 내지 않는다."""
    seen = {k.strip() for k in (pf_seen or "").split(",") if k.strip()}
    pick = opts.get("pc")

    def look(v, code=409):
        return code, _launch_loc(iid, back, look=v), None

    def measure():
        got = preflight_kinds(row, conn)
        try:
            import next_view            # 늦은 import — next_view 가 이 모듈을 import 한다
            next_view.unreach_put(iid, row.get("body"), got["results"])
        except Exception:               # noqa: BLE001 — 캐시 한 줄이 띄우기를 막으면 안 된다
            pass
        return got

    def unseen_warning(got):
        if fold_form is not None:
            return 200, "", LaunchResult("confirm", code=200,
                                         html=_preflight_page(iid, row, fold_form, pf=got, quick=True))
        return look("pf", 200)

    def queued(res):
        return 200, _launch_loc(iid, back, look="queued"), res

    def failed(res):
        _log_launch_fail(conn, iid, res.reason, res.maybe, res.unsure)
        return res.code, _launch_loc(iid, back, anchor=True), res

    pf = None
    did_stop = False
    if stop_first:
        refused = _before_stop(conn, iid, pick)
        if refused is not None:
            return failed(refused)
    if stop_first and not pf_force:
        pf = measure()
        if any(k not in seen for k in preflight_shown(pf)):
            return unseen_warning(pf)
    if stop_first and (res := _wait_before_stop(conn, iid, row, opts, prompt)):
        return queued(res) if res.kind == "queued" else failed(res)
    if stop_first:
        stopped, _why, kind = _stop_with_look(conn, iid, pick=pick)
        if not stopped:
            return look(kind)
        did_stop = kind == "stopped"
    guard = sessguard.check_start(conn, iid, there=None, pick=pick)
    if not guard.ok:
        return look(_guard_look(guard, stop_first))
    if not pf_force:
        if pf is None or did_stop:
            pf = measure()
        unseen = [k for k in preflight_shown(pf) if k not in seen]
        if unseen:
            if not did_stop:
                return unseen_warning(pf)
            return failed(LaunchResult("fail", code=409, reason="쉬는 세션을 멈춘 뒤 다시 잰 경고가 새로 섰다 — "
                                       + "·".join(_PF_WORDS[k] for k in unseen)))
    res = _launch_or_wait(conn, iid, row, opts, prompt)
    if res.kind == "queued":
        return queued(res)
    if res.kind == "taken":
        return look("taken")        # `[띄우기 실패]` 로그는 안 남긴다 — 먼저 잡은 발사가 떴는데 실패로 읽힌다
    if res.kind == "ok":
        return 200, _launch_loc(iid, back, launched=res.bg), res
    return failed(res)


class NewLaunch(NamedTuple):
    """`launch_new` 의 답 — `launched` 떴나, `loc` 은 사람이 갈 자리(떴으면 대화 면
    `/issues/<N>/talk`, 아니면 그 이슈 머리 줄 — `look=` 을 싣는다), `why` 는 띄우지 않은 까닭 한 줄, `bg` 는 뜬 세션 id8. `waiting` 이면 실패가 아니라 API 자리를
    기다린다(`_wait_slot`). `unsure` 면 안 떴다고 못박을 수 없다 — 부른 쪽이 그 이슈를 대기열에 되돌리면 둘이 뜬다(이슈 #20897)."""
    launched: bool
    loc: str
    why: str = ""
    bg: str = ""
    waiting: bool = False
    unsure: bool = False


def _round_at(iid, bg):
    """뜬 세션이 몇 회차인가 — 행을 못 읽으면 0."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            rows = tracker.sessions_for(conn, iid)
    except sqlite3.Error:
        return 0
    return next((len(rows) - n for n, r in enumerate(rows) if r["bg_id"] == bg), 0)


def talk_loc(iid):
    """대화 면 주소(#2245) — 새 이슈 판 「담고 세션 시작」이 뜨면 가는 자리(판단 24)."""
    return f"/issues/{int(iid)}/talk"


def _look_why(look):
    """한 번 누름이 돌려보낸 까닭(`look=`) → 판 바닥 한 줄. 머리 줄 글(`next_view.LOOK_TEXT`)을 쓰되, 경고(`pf`)는 판에
    「아래 경고」가 없어 말을 바꾼다."""
    if look == "pf":
        return "띄우기 전 경고(닿지 않는 자원·선행 미완)가 섰다 — 이슈 머리 줄에서 보고 띄운다"
    try:
        import next_view            # 늦은 import — next_view 가 이 모듈을 import 한다
        return next_view.LOOK_TEXT.get(look, "띄우지 않았다")
    except Exception:               # noqa: BLE001 — 문구 하나가 답을 막으면 안 된다
        return "띄우지 않았다"


def _called_mode(conn, row):
    """세션이나 CLI 가 부른 발사의 방향(이슈 #20611) — 화면에서 사람이 누른 것이면 "". 방향을 고른 사람이 없으니 자동 발사와 같은
    차례로 고르고, 세션 행이 없으면 처음 뜨는 회차라 「자동 발사 방향」도 본다. 세션인지는 `auth.session_caller` 만으로는 모른다 —
    그 표식은 `bin/console` 만 싣고 `bin/issue-*` 는 출처 머리(`config.cli_src_headers`)로 온다."""
    if not launchmode.takes_mode(row) or not (disposition.from_session() or tracker.src_kind_now() == "cli"):
        return ""
    return launchmode.auto(conn, row, first="" if tracker.sessions_for(conn, row["id"]) else "auto")


def launch_opts_default(conn, row=None, mode=None):
    """설정 `launch.*`(`/settings`) 저장값 → `_launch_core` 의 `opts`·방향(mode) — 방향은 `mode` 인자(목록 안), 이슈 행 `row` 에 적힌
    것, 설정 차례이고 세션이나 CLI 의 부름이면 자동 차례(`_called_mode`)다(이슈 #20611). `mode` 인자는 코드가 못박은 방향이라 이슈에 적을 값(`record_mode`)은 비운다. 새 이슈에는 앞 회차가 없어 이 값이 그대로
    쓰인다(이슈 #2344 판단 25, r1 점검 문항 26). 권한 확인 생략·폰 알림은 설정이 「1」이면 켠다(사람 발사 폼은 설정이 초기
    체크만 정하지만, 새 이슈 판에는 고르는 칸이 없어 설정값이 곧 고른 값이다). 권한 모드(plan 등)가 서면 생략은 끈다 —
    `handle_session_launch` 와 같은 상호 배타. 목록 밖 값은 `handle_session_launch` 와 같은 자리로 떨어진다."""
    d = driver.launch_settings(conn)
    model = d["launch.model"] if _launch_ok("model", d["launch.model"], conn) else "opus"
    effort = d["launch.effort"] if _launch_ok("effort", d["launch.effort"], conn) else "-"
    perm_mode = d["launch.perm_mode"] if d["launch.perm_mode"] in claude_run.PERM_MODES else ""
    fixed = launchmode.clean(mode)
    record = "" if fixed else _called_mode(conn, row) or launchmode.recorded(row) or launchmode.setting(conn)
    return {"model": model, "effort": effort, "ctx_max": parse_ctx(d["launch.ctx_max"], default=d["launch.ctx_max"]),
            "notify": 1 if d["launch.notify"] else 0,
            "skip_perms": 0 if perm_mode else (1 if d["launch.skip_perms"] else 0),
            "perm_mode": perm_mode, "mode": launchmode.with_perm(fixed or record, perm_mode), "record_mode": record}


@tracker.hand_press()
def launch_new(conn, iid, *, back="/issues", mode=None):
    """새 이슈 판의 띄우기 알맹이(이슈 #2344 판 3, 판단 24·25) → `NewLaunch`.

    옵션은 설정 `launch.*`(`launch_opts_default`, 모델은 `_unpicked_model`), 발사문은 `session_prompt(row, mode)` — 첫 말은 이슈 본문이라 첨부 줄과
    함께 실린다. 가드·경고·실패 로그는 이슈 상세 머리 줄의 한 번 누름(`_quick_launch`)을 그대로 탄다: 산 세션·인계 잠금
    등은 띄우지 않고 머리 줄 주소(`look=`)와 까닭을 돌려주고, 띄우다 실패하면 `[띄우기 실패]` 로그가 남는다. 성공이면 대화
    면으로 간다(「들어온 길이 면을 정한다」, #2245 결정 3). `mode` 를 주면(`SESSION_MODES` 안) 이슈에 적힌 방향과 설정 대신 쓴다
    (규칙 점검 맡기기는 조사, 이슈 #20293 판 2)."""
    row = tracker.get(conn, iid)
    if row is None:
        return NewLaunch(False, "/issues", "없는 이슈다")
    opts = launch_opts_default(conn, row, mode)
    opts["model"] = _unpicked_model(conn, iid, opts["model"])
    _code, loc, res = _quick_launch(conn, iid, row, opts, session_prompt(row, opts["mode"]), back=back)
    if res is not None and res.kind == "ok":
        return NewLaunch(True, talk_loc(iid), "", res.bg)
    if res is not None:
        return NewLaunch(False, loc, res.reason or "띄우지 못했다", waiting=res.kind == "queued",
                         unsure=bool(res.maybe or res.unsure or res.bg))
    look = (urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query).get("look") or [""])[0]
    return NewLaunch(False, loc, _look_why(look))


def _pick_on_launch(conn, iid, form):
    """띄우기 폼의 `repo` 칸(「안 정함」 이슈의 띄우기 판, 이슈 #20179 판 5 작업 4) → 거절 글(없으면 빈 글). 저장소가 안 정해진 이슈(`repos.repo_key_for` 가 빈
    키)만 받아 발사 **전에** `repos.pick(…, where="띄우기에서 골랐다")` 로 꼬리표를 붙이고 로그를 남긴다. 이미 정해진 이슈의 칸은 무시한다 — 바꾸기는 이슈
    정보의 다시 고르기다. 칸이 없거나 비면 아무것도 안 한다(옛 거절 `UndecidedRepo` 가 그대로 선다). 못 고르면(모르는 저장소·세션을 못 띄우는 저장소·머지
    요청이 줄에 선 이슈·팀 규칙) 아무것도 안 쓰고 사람 글(`repo_pick.refusal_text`)이다 — 부른 쪽이 409 로 낸다. 커밋하므로 거래 밖에서 부른다."""
    key = _f(form, "repo").strip()
    if not key or repos.repo_key_for(conn, iid):
        return ""
    try:
        repos.pick(conn, iid, key, where=repo_pick.WHERE_LAUNCH)
    except repos.PickRefused as e:
        return repo_pick.refusal_text(e, "세션을 띄우지 않았다")
    import sessionlist  # 함수 안 — 순환 회피(`repo_pick.handle_post` 와 같다)
    sessionlist.drop_list_cache()           # 목록·머리 줄이 새 저장소를 보게 한다
    return ""


def handle_session_json(iid, form):
    """POST /issues/<id>/session 에 `fmt=json` — 새 이슈 판의 「파일 빼고 세션 시작」·「다시 올리기」 뒤 띄우기(r1 점검
    문항 7) → (code, 답 사전 `{ok, issue, launched, talk, loc, why}`, API 자리를 기다리면 `ok` 와 `waiting` 이 참). 옵션 칸을 읽지 않고 `launch_new` 를 탄다 — 판에는 옵션
    고르기가 없다(판단 25). 조각·옮기는 중·조정 이슈·등록만 판처럼 이슈 상세의 사람 발사가 따로 다루는 이슈는 띄우지 않고
    상세로 보낸다(판은 막 만든 이슈에만 이 길을 부른다)."""
    back = safe_back(_f(form, "back"))
    out = {"ok": False, "issue": int(iid), "launched": False, "talk": "", "loc": detail_loc(iid, back), "why": ""}
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, {**out, "why": "없는 이슈다"}
            if (row.get("kind") == "idea" or coord.is_coord(row) or _migrate_hold_line(row)
                    or _held_session_refusal(conn, iid, row) is not None):
                return 409, {**out, "why": "이 이슈는 상세에서 띄운다"}
            refused = _pick_on_launch(conn, iid, form)
            if refused:
                return 409, {**out, "why": refused}
            got = launch_new(conn, iid, back=back)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {**out, "why": f"저장소 오류 — {str(e) or e.__class__.__name__}"}
    if got.launched:
        return 200, {**out, "ok": True, "launched": True, "talk": got.loc, "loc": got.loc}
    if got.waiting:
        return 200, {**out, "ok": True, "waiting": True, "loc": got.loc, "why": got.why}
    return 409, {**out, "loc": got.loc, "why": got.why}


def _unpicked_model(conn, iid, default):
    """모델을 안 고른 띄우기가 쓸 모델 — Claude 만 켠 관제소는 설정 값 `default` 다. API 모델을 켠 관제소는 이슈가 다음에 뜰 모델(`next_model`)이다:
    둘 다 켰으면 이슈만 보고 묻는 자리(`driver.pick(iid=)`)와 같은 구동기로 떠야 하고, API 만 켰으면 이슈에 고른 모델이 첫 서버의 모델로 바뀌지
    않아야 한다."""
    if driver.API not in driver.enabled(conn):
        return default
    model = next_model(conn, iid)
    if model in SESSION_MODELS and not driver.by_model(conn):       # Claude 를 끄기 전에 고른 모델이다. 설정이 고른 것이 앞선다
        return default
    return model if _launch_ok("model", model, conn) else default


def form_model(conn, iid, form, d=None):
    """발사 폼 `form` 으로 이슈 `iid` 를 띄울 모델 — 폼의 것, 칸이 없으면 `_unpicked_model`, 목록 밖이면 설정(`d`, `driver.launch_settings`)이다."""
    default = (d or driver.launch_settings(conn))["launch.model"]
    model = _f(form, "model") or _unpicked_model(conn, iid, default)
    return model if _launch_ok("model", model, conn) else default


def _posted_mode(conn, row, form, perm_mode):
    """발사 폼 제출의 방향(이슈 #20611) → (이번 발사문의 방향, 이슈에 적을 방향). 누가 불렀나로 갈린다.

    - 세션(`disposition.from_session` — `bin/issue-launch` 는 출처의 세션 칸, `bin/console post` 는 호출자 표식): 방향 칸을 안
      보고 자동 차례(`_called_mode`)다. 승인을 받을 이슈를 세션이 `do` 로 띄우면 막이가 풀린다.
    - 세션 밖의 CLI(사람 터미널, 배치의 `issue-launch`): 보낸 칸, 없으면 자동 차례. 폼의 처음 값을 본 적이 없는 부름이다.
    - 화면의 사람: 보낸 칸, 없거나 목록 밖이면 폼의 처음 값(`launchmode.manual`).

    권한 모드 plan 은 그 자체가 「설계까지」라는 표기라 발사문의 방향을 내린다(적을 방향은 그대로) — 안 내리면 머리말(처리하고
    닫아라)과 꼬리(닫지 마라)가 어긋난 채 한 발사문에 실린다(이슈 #660)."""
    sent = launchmode.clean(_f(form, "mode"))
    if not launchmode.takes_mode(row):
        mode = sent or launchmode.setting(conn)
    else:
        mode = ("" if disposition.from_session() else sent) or _called_mode(conn, row) or launchmode.manual(
            conn, row, sessions=len(tracker.sessions_for(conn, row["id"])))
    return launchmode.with_perm(mode, perm_mode), mode


def handle_session_press(iid, form):
    """POST /issues/<id>/session 에 `quick=1`·`fmt=json` — 화면을 떠나지 않는 한 번 누름의 답(이슈 #20795) → (코드, 답 사전
    `{ok, how, said, round, loc}`). 띄우는 길과 막이는 `handle_session_launch` 그대로이고 답의 꼴만 다르다.

    `how` 는 다섯이다. `launched` 떴다(`round` 회차), `queued` API 자리를 기다리는 줄에 섰다(자리가 나면 저절로 뜬다), `no` 안 떴다, `confirm` 화면이 말하지 않은 경고가 새로 섰다(`loc` 의 머리 줄에서 보고 다시
    누른다), `unsure` 떴는지 모른다. `said` 는 이번 누름의 글이다. 이슈 머리 줄은 다른 일이 차지하면 실패를 안 적으니 거기서 읽지 않는다.
    접이 표식(`fold`)은 뺀다 — 고친 값을 되실을 확인 화면은 이 답에 못 싣는다."""
    told = {}
    code, html, loc = handle_session_launch(iid, {k: v for k, v in form.items() if k != "fold"}, told=told)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(loc or "").query)
    look, bg, res = q.get("look", [""])[0], q.get("launched", [""])[0], told.get("res")
    bg = bg or (res.bg if res is not None and res.kind == "ok" else "")   # `back` 에 따라 주소가 `launched=` 를 버린다(`flow.back_loc`)
    rnd = _round_at(iid, bg) if bg else 0
    if bg:
        how, said = "launched", f"{rnd}회차를 띄웠다" if rnd else "세션을 띄웠다"
    elif look == "pf":
        how, said = "confirm", _look_why(look)
    elif look == "queued":
        how, said = "queued", _look_why(look)
    elif told.get("away"):
        how, said = "no", f'{told["away"]}. 그래서 띄우지 않았다'
    elif look:
        how, said = "no", _look_why(look)
    elif told.get("why"):
        how, said = "no", launch_fail_said(told["why"])
    elif res is not None:
        how = "unsure" if res.maybe or res.unsure else "no"
        said = launch_fail_said(res.reason, res.maybe) + (". 세션이 떠 있을 수도 있다" if how == "unsure" else "")
    elif loc:                               # 조정 이슈 — 세션이 아니라 이슈 조정자를 불렀다
        how, said = "launched", "이슈 조정자를 불렀다"
    else:                                   # 한 번 누름 갈래 앞의 거절 화면(옮기는 중, 저장소 오류 등)
        import delegate_view                # 함수 안 — delegate_view 가 이 모듈을 싣는다
        how = "unsure" if code == 500 else "no"
        said = "없는 이슈다" if code == 404 else " — ".join(x for x in delegate_view._alert_parts(html)[:2] if x)
    if how in ("no", "unsure") and code < 400:
        code = 409
    return code, {"ok": how in ("launched", "queued"), "how": how, "said": said, "round": rnd, "loc": ui.addr(loc) if loc else ""}


@tracker.manual_entry
def handle_session_launch(iid, form, preflight_origin=None, told=None):
    """사람 발사(이슈 상세 머리 줄·「옵션 바꿔 띄우기」 접이·인박스·확인 화면 재제출). prompt 가 비면 session_prompt(row) 기본값. model·effort·
    perm_mode·ctx_max 는 폼 값이 허용 목록 밖이거나 비면 **`/settings` 의
    launch.* 기본**(이슈 #240 C4, `defaults.load(conn, "launch")` — 행이 없으면
    공장값 opus·'-'·'-'·70)으로 떨어진다. 방향(mode)은 `_posted_mode` 가 고른다. skip_perms·notify 는
    설정과 무관하게 명시 체크("1")만 켠다(이슈 #45) — 설정은 폼의 초기 체크
    상태만 정한다. 「자동 이어발사」 칸은 없다(이슈 #1481) — 넘기는 세 길이 그 값을
    안 보므로 발사 행의 `auto_next` 는 0 으로 박힌다(컬럼은 남는다). cwd 는 폼 필드가 아니라 등록 저장소 자리다(`dispatch.launch_place`).
    seq=`i<iid>x<회차>`(회차 = 그 이슈의
    기존 issue_session 행 수 + 1 — 재발사도 라벨이 안 겹친다) ·
    display=`#N [R-k/n ]K회 <이슈 제목>`(R=사슬 출발 번호, #1225)(`_session_display`, 최종 이름 40자, claude --name —
    `claude agents` 목록에 이 이름으로 즉시 노출돼 어느 판의 몇 번째 세션인지 바로 식별된다.
    seq 는 DB 라벨로만 남고 이름에는 안 들어간다 — 이슈 #1208).

    **세션 id 는 발사 출력에서 받는다**(2026-08-14, 이슈 #25). 종전엔 uuid4 를
    미리 만들어 `--session-id` 로 박았지만 `claude --bg` 는 그 플래그를 무시하고
    스스로 발급한다 — 대신 stdout 의 `backgrounded · <id8>` 이 같은 역할을
    한다(발사와 동기라 시간 기반 매핑이 아니다). id 를 못 읽으면 세션이 떴는지
    아닌지가 아니라 **조작할 수단이 없는** 상태라, 성공 302 로 접지 않고
    화면으로 올린다(옛 wrapper 가 아직 ~/bin 에 깔린 경우가 이 모양이다).

    conn 은 dispatch.run_claude 호출(최대 20초) 동안에도 열어 둔다 — 이 conn
    으로 하는 쿼리는 전부 SELECT/이번 함수의 마지막 add_session 뿐이라 다른
    writer 를 막지 않는다(WAL). launch 예외(TimeoutExpired 포함)는 잡아
    화면으로 — 302 로 삼키면 "떴다"로 읽힌다(meetings durable). rc!=0 도
    마찬가지로 화면 알림. 성공은 add_session 기록 + 302 상세 — 새 세션 행이
    곧 확인이라 alert 한 장을 더 쌓지 않는다(spec 문구 대신 이 판단, 브리프
    Step 3 NOTE).

    add_session 은 launch(rc=0) *뒤* 라 여기서 실패해도(3-writer 락 등) outer
    의 sqlite3.Error → _db_fail("아무것도 바뀌지 않았다")로 접으면 거짓말이
    된다 — 세션은 이미 떠 있다. 그래서 이 호출만 따로 감싸 정직한 문구로
    낸다(재발사 유혹 차단). connect/get/sessions_for 등 launch *전* DB 읽기
    실패는 여전히 outer(_db_fail)로 — 거긴 정말 아무것도 안 바뀌었다.

    `preflight_origin` 은 프리플라이트 인터스티셜의 재제출 주소를 부르는 쪽이
    정하는 자리다 — 인박스 발사(`inbox.handle_launch`)가 자기 주소를 넘겨
    「그래도 띄우기」가 승격을 건너뛰지 않게 한다(`_preflight_page` 참고).

    **산 세션 가드(이슈 #841 spec 9.2)** — 프리플라이트 앞에서 `sessguard.check_start` 가 이
    이슈의 산 세션을 잰다. 산 세션이 있거나 레지스트리를 못 읽었거나 인계 잠금 중이면 발사하지 않고
    거절 화면(`_guard_page`)을 낸다 — HTTP 409 에 loc "" 이라 `inbox.handle_launch` 도 이를 실패로 읽는다.
    **`pf_force` 는 프리플라이트만 건너뛰고 이 가드는 못 건너뛴다.** 거절 화면의 「멈추고 다시 띄우기」는
    같은 폼 값에 `stop_first=1` 을 실어 다시 보내고, 그러면 `_stop_for_manual` 이 쉬는 세션을 멈춘 뒤
    같은 가드를 한 번 더 지난다 — `stop_first` 는 거절을 푸는 열쇠가 아니다.

    **상태 코드(이슈 #1248)** — 성공 판정은 늘 `loc` 이고(호출부 셋이 그렇게 읽는다), 코드는 화면 밖 호출자
    (`bin/console post` 처럼 코드만 찍는 길)를 위한 것이다. 200 으로 접으면 거절이 성공으로 읽혀 세션이 안 뜬 줄
    모른다(2026-10-22 실측). 거절(산 세션 가드·옮기는 중·발사 자리 없음) 409, 발사가 실패로 돌아옴 502, 떴는지
    모를 내부 실패 500. 프리플라이트는 거절이 아니라 확인 화면이라 200 이다. API 자리가 없어 줄에 세운 것(`_wait_slot`)도 `loc` 이 서고, 그
    주소에 `look=queued` 가 실린다 — 화면 밖 호출자(`bin/issue-launch`)는 그것으로 뜬 것과 가른다.

    **조정 이슈(태그 `조정`)는 현재 조정자를 부른다**(이슈 #841 spec 6절) — 가드·프리플라이트 앞에서
    `coord.call` 로 간다. 그 발사 카드의 textarea 는 비어 있어(`_launch_textarea`) 받은 글(개행 정규화,
    앞뒤 공백 제거)이 그대로 사람 말로 실리고, 비었으면 「사용자 말 아님」 호출 머리만 간다.
    model·effort 는 새 조정자를 띄울 때만 쓰인다. 성공은 상세로 302, 실패는 alert 화면.

    **한 번 누름(`quick=1`, 이슈 #1487 결정 18·19)** — 이슈 상세 머리 줄 단추가 싣는다. 칸은 위와 똑같이 검증하고 응답
    꼴만 바뀐다: 거절 화면·확인 화면 대신 그 이슈 머리 줄로 302 한다(`_quick_launch`, `look=` 값과 `[띄우기 실패]`
    로그). 옮기는 중·조정 이슈·조각 거절은 이 갈래 앞이라 지금 그대로다. 인박스 문(`preflight_origin`)은 이 갈래를
    타지 않는다. `told` 에 사전을 주면 이번 누름이 안 된 까닭을 적는다(`why`·`away`·`res` — `handle_session_press`). 띄우는 알맹이(`_launch_core`)는 두 갈래가 같다. 「옵션 바꿔 띄우기」 접이(`fold=1`)가 그려지지 않은
    경고를 만나면 302 대신 고친 값을 되싣는 확인 화면(200)이다 — 접이에서 고친 값을 버리지 않는다(결정 5 기준)."""
    told = {} if told is None else told
    opened = None                # 이번 요청이 결정 답으로 연 행(`launchmode.open_answer`)
    picked = contextlib.ExitStack()         # 아래의 물음(PC, 폴더 신뢰, 산 세션, 구동기)을 이 폼의 모델로 답하게 한다
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None:
                return 404, ui.page("이슈", ui.empty("없는 이슈다"),
                                    active="/issues"), ""
            if row.get("kind") == "idea" and preflight_origin is None:
                # 이슈 문(`/issues/<id>/session`)으로 들어온 조각은 거절한다
                # (이슈 #354 코드리뷰 Critical-3 의 나머지 반쪽). `/issues`
                # 관점에서 조각은 이슈가 아니고(뷰가 그렇게 정의한다), 여기서
                # 발사하면 승격 없이 세션만 붙어 어느 화면에서도 못 닿는 상태가
                # 된다. 인박스 문은 `preflight_origin` 을 넘기므로 안 걸린다 —
                # 그 시점 행은 아직 조각인 게 정상이다(승격은 발사 성공 뒤).
                #
                # **낡은 탭이 진짜 방아쇠다**: 이 수리 전에 열려 있던
                # 프리플라이트 화면은 재제출 action 이 `/issues/<id>/session`
                # 이라, 배포 뒤 그 탭에서 「그래도 띄우기」를 누르면 고친 문을
                # 그대로 비껴간다.
                return 404, ui.page("이슈", ui.empty(
                    "조각은 이슈가 아니다 — 인박스에서 발사해라"),
                    active="/issues"), ""
            # 브라우저는 textarea 개행을 CRLF 로 보낸다 — 견주기 전에, 그리고 세션에 넘기기
            # 전에 LF 로 맞춘다(이슈 #847, `_norm_text`).
            raw_prompt = _norm_text(_f(form, "prompt")).strip()
            d = driver.launch_settings(conn)
            model = form_model(conn, iid, form, d)
            effort = _f(form, "effort", d["launch.effort"])
            if not _launch_ok("effort", effort, conn):
                effort = d["launch.effort"]   # 밖 값은 설정 기본(model 과 같은 계약)
            refused = _held_session_refusal(conn, iid, row)
            if refused is not None and _f(form, "decision").strip():
                # 세션이 어느 결정의 사람 답으로 띄우는지 댔다(이슈 #20724) — 확인되면 이번 요청에서만 지나간다.
                did, said, why = launch_answer.check(conn, row, _f(form, "decision"), _f(form, "reading"))
                if why:
                    return 409, ui.page("이슈", ui.alert("그 결정의 답으로는 띄우지 못한다", why,
                                                                 f"승인 카드로 묻는다: {disposition.approve_command(iid)}")
                                        + _back_card(iid), active="/issues"), ""
                opened, refused = launchmode.open_answer(conn, iid, did, said), None
            if refused is not None:
                # 위임 처분 「등록만」 판(이슈 #1963 설계 6.3) — 세션 손 발사(`issue-launch`·`bin/console post`)는 사람 승인이 없으면 거절한다.
                # 표식 `hold:no-launch` 는 자동 길만 막고 이 손 발사 길은 지나가서, 세션이 등록하자마자 띄우면 저녁
                # 알림이 실을 것이 없어진다. 사람(web)의 발사는 지나가고 `_mark_doing` 이 표식을 떼며 되돌림을 남긴다.
                return refused
            held = _migrate_hold_line(row)
            if held:
                # 옮기는 중(이슈 #1165 A8) — 가드·프리플라이트·조정 갈래 앞에서 거절한다.
                return 409, ui.page("이슈", ui.alert(
                    "발사를 거절했다", held, f"태그 {tracker.MIGRATE_HOLD_TAG} 를 떼면 다시 발사할 수 있다")
                    + _back_card(iid), active="/issues"), ""
            if coord.is_coord(row):
                # 조정 이슈 — 사람이 화면에서 누른 발사는 현재 조정자 호출이다(이슈 #841 spec 6절).
                # 아래 가드보다 앞이다(쉬는 조정자를 정지하면 안 된다). 발사 카드의 textarea 는
                # 비어 있어(`_launch_textarea`) 받은 글이 그대로 사람 말이다 — 브라우저 CRLF 만
                # LF 로 맞춘다. 비었으면 「사용자 말 아님」 호출 머리만 간다.
                try:
                    ok, line = coord.call(
                        conn, iid, who="사람(조정 이슈 화면)",
                        text=raw_prompt, model=model, effort=effort)
                except Exception as e:  # noqa: BLE001 — 글을 넣거나 띄운 뒤의 기록 실패일 수 있다
                    # 바깥 `_db_fail`(「아무것도 바뀌지 않았다」)로 접으면 거짓이다.
                    return 500, ui.page("이슈", ui.alert(
                        "이슈 조정자 호출을 확정하지 못했다", _exc_line(e),
                        "이슈 조정자에게 글이 갔거나 새 이슈 조정 세션이 떴을 수도 있다 — 시스템 탭에서 "
                        "확인해라") + _back_card(iid), active="/issues"), ""
                if not ok:
                    return 502, ui.page("이슈", ui.alert(
                        "이슈 조정자를 부르지 못했다", line,
                        "이슈 조정 세션 상태를 시스템 탭에서 확인해라") + _back_card(iid),
                        active="/issues"), ""
                # 결정 재개 표식은 남긴다 — 사람이 부른 것이 결정 답은 아니다(`_coord_launch`).
                _mark_doing(conn, iid, row, keep_decision_mark=True)
                return 200, "", detail_loc(iid, safe_back(_f(form, "back")))
            picked.enter_context(driver.choosing(int(iid), model or "-"))
            # 다른 PC 의 세션(이슈 #20676) — 저장소를 고르고 폴더 신뢰를 재기 전에 묻는다. 뒤에 물으면 고쳐도 못 띄울 까닭을 먼저 댄다.
            quick = _f(form, "quick") == "1" and preflight_origin is None
            try:
                pick = dispatch.pick_pc(conn, _f(form, "pc"), iid)
            except repos.NoLaunchRepo as e:
                if quick:
                    _log_launch_fail(conn, iid, str(e))
                    told["why"] = str(e)
                    return 409, "", _launch_loc(iid, safe_back(_f(form, "back")), anchor=True)
                return 409, ui.page("이슈", ui.alert("그 PC 에는 못 띄운다", str(e), "세션은 뜨지 않았다") + _back_card(iid),
                                    active="/issues"), ""
            try:
                away = sessguard.far_block(conn, iid, pick=pick)
            except sessguard.RegistryError:
                away = ""               # 못 읽었다는 말은 아래의 가드가 한다
            if away:
                if _f(form, "quick") == "1" and preflight_origin is None:
                    told["away"] = away
                    return 409, "", _launch_loc(iid, safe_back(_f(form, "back")), look="far")
                v = sessguard.check_start(conn, iid, there=None, pick=pick)
                if away != v.reason:    # 여기서 쉬는 옛 세션을 멈춰도 못 띄운다 — 그 단추를 내지 않는다
                    v = v._replace(ok=False, live=(), lease=None, reason=away)
                return 409, _guard_page(iid, row, form, v, origin=preflight_origin), ""
            to_places = _f(form, "to_places") == "1"        # 바뀔 자리를 보고 눌렀다(`_console_text_page`)
            asked = "" if to_places else _console_text_page(conn, iid, row, form, raw_prompt, pick, preflight_origin)
            if asked:                   # 저장소 꼬리표를 붙이기 앞이다
                return 409, asked, ""
            # 「안 정함」 이슈의 띄우기 판(이슈 #20179 판 5 작업 4) — 고른 저장소를 발사 전에 꼬리표로 붙인다. 거절이면 띄우지 않는다
            # (아무것도 안 썼다). 빠른 길은 다른 거절처럼 `[띄우기 실패]` 로그를 남기고 머리 줄로, 접이·확인 화면 길은 거절 화면이다.
            why_pick = _pick_on_launch(conn, iid, form)
            if why_pick:
                if _f(form, "quick") == "1" and preflight_origin is None:
                    _log_launch_fail(conn, iid, why_pick)
                    told["why"] = why_pick
                    return 409, "", _launch_loc(iid, safe_back(_f(form, "back")), anchor=True)
                return 409, ui.page("이슈", ui.alert("저장소를 못 정했다", why_pick, "세션은 뜨지 않았다") + _back_card(iid),
                                    active="/issues"), ""
            row = tracker.get(conn, iid) or row
            # 위험 플래그는 명시 체크("1")만 켠다 — 폴백으로 켜지는 경로가 없다.
            skip_perms = 1 if _f(form, "skip_perms") == "1" else 0
            perm_mode = _f(form, "perm_mode", d["launch.perm_mode"])
            if perm_mode not in claude_run.PERM_MODES:
                perm_mode = ""          # '-'·밖 값은 '지정 안 함'
            if perm_mode:
                skip_perms = 0          # 상호 배타 — 설계만 하는 세션에 권한
                                        # 생략은 의미가 없고 조합은 argv 가 끊는다
            mode, record_mode = _posted_mode(conn, row, form, perm_mode)
            # 사람이 textarea 를 손대지 않았으면 발사 시점 로그로 방향에 맞는 전문을
            # 다시 그려 갈아 끼운다. 편집했으면 그 본문이 이기고 방향은 꼬리로만
            # 실린다 — 편집 유실 0, JS 0줄. 「손대지 않음」은 둘 중 하나다(이슈 #847):
            # 지금 그린 'do' 전문과 같거나, 카드가 그린 시점의 지문(`prompt_base`)과
            # 같거나. 지문 쪽이 없으면 화면을 연 뒤 붙은 로그 한 줄에 판정이 뒤집힌다.
            # 지문은 제출된 글에서 다시 계산해 견주므로 맞지 않는 지문은 아무 일도 안 한다.
            # 견주기는 칸에 보인 글(`fill_machine` 을 거친 글)과 한다. 편집본은 통째로 사람 글이라
            # `protect` 로 감싼다 — 칸에서 본 글자 그대로 세션에 간다(이슈 #1153).
            # 자리표시를 안 채운 폼(`prompt_raw`, 이슈 #20676)이면 보인 글도 안 채운 글이고, 편집본의 자리표시는 띄우는 PC 가 채운다.
            unfilled = _f(form, "prompt_raw") == "1"
            edited = not _untouched(form, row, raw_prompt)
            prompt = (session_prompt(row, mode) if not edited
                      else _edited_raw(row, raw_prompt) if unfilled else prompt_pieces.protect(raw_prompt))
            if not raw_prompt and (press := queued_press(conn, row)) and press.get("prompt"):
                prompt, edited = _late_answers(conn, iid, press), True          # 글 칸이 없는 「지금 띄우기」 — 줄에 세울 때 고친 글을 안 잃는다
            if to_places:               # 사람이 적은 중괄호를 감싼 뒤라 새로 넣는 자리표시만 띄우는 PC 가 채운다
                prompt = prompt_pieces.to_places(prompt, _prompts(row))
            auto_next = 0   # 칸을 걷었다(이슈 #1481) — 넘기는 세 길은 이 값을 안 본다
            notify_flag = 1 if _f(form, "notify") == "1" else 0
            ctx_max = parse_ctx(_f(form, "ctx_max"),
                                default=d["launch.ctx_max"])
            # 예약 발사(이슈 #142 2항)는 이슈 #354 에서 접었다 — 실사용
            # 0행이라 폼·이 분기·batch tick 호출(fire_launch_scheds)을
            # 걷어냈다. `launch_sched` 표는 남겨 뒀다(tracker.py 참고).
            # 산 세션 가드(이슈 #841 spec 9.2) — 한 이슈에 산 세션은 하나다. **`pf_force`
            # 를 보지 않는다**: 프리플라이트는 건너뛰어도 이 거절은 못 건너뛴다(옛 경고는
            # 「그대로 발사」로 지나갔고 쉬는 세션 위로 둘째 세션이 28분 겹쳤다, #691).
            # 「멈추고 다시 띄우기」(`stop_first=1`)는 쉬는 세션을 멈춘 뒤 같은 가드를 다시
            # 지난다 — 정지가 안 먹었거나 그 사이 가드가 다시 걸리면 발사 없이 거절 화면에
            # 사유를 얹는다. 정지 뒤에도 프리플라이트는 한 번 더 탄다(단추가 `pf_force` 를
            # 안 싣는다).
            opts = {"model": model, "effort": effort, "ctx_max": ctx_max, "notify": notify_flag,
                    "skip_perms": skip_perms, "perm_mode": perm_mode, "mode": mode, "record_mode": record_mode, "pc": pick, "edited": edited}
            import flow     # 함수 안 — flow 가 이 모듈을 부른다(순환)
            here = flow.back_loc(form)          # 지금 화면의 진단 판에서 눌렀다(`back=now`, 이슈 #20018) — 뜨면 그 화면에 남는다
            back = here or safe_back(_f(form, "back"))
            if _f(form, "quick") == "1" and preflight_origin is None:
                # 한 번 누름(이슈 #1487 결정 18·19) — 칸 검증은 위와 같고 응답 꼴만 다르다. 거절·경고·실패는 화면
                # 대신 그 이슈 머리 줄로 302 한다(`_quick_launch`).
                code, loc, res = _quick_launch(
                    conn, iid, row, opts, prompt, back=back,
                    stop_first=_f(form, "stop_first") == "1", pf_seen=_f(form, "pf_seen"),
                    pf_force=_f(form, "pf_force") == "1",
                    fold_form=form if _f(form, "fold") == "1" else None)
                told["res"] = res
                if res is not None and res.kind == "confirm":
                    return 200, res.html, ""
                return code, "", here if here and res is not None and res.kind == "ok" else loc
            stopped, note = True, ""
            if _f(form, "stop_first") == "1":
                refused = _before_stop(conn, iid, pick)
                if refused is not None:
                    return refused.code, ui.page("이슈", refused.html + _back_card(iid), active="/issues"), ""
                if res := _wait_before_stop(conn, iid, row, opts, prompt):
                    if res.kind == "queued":
                        return 200, "", _launch_loc(iid, safe_back(_f(form, "back")), look="queued")
                    return res.code, ui.page("이슈", res.html + _back_card(iid), active="/issues"), ""
                stopped, note = _stop_for_manual(conn, iid, pick=pick)
            guard = sessguard.check_start(conn, iid, there=None, pick=pick)
            if not stopped or not guard.ok:
                return 409, _guard_page(iid, row, form, guard,
                                        origin=preflight_origin, note=note), ""
            # 발사 전 프리플라이트(이슈 #107 5항) — pf_force=1 재제출로만
            # 지나간다. 세션 하나를 통째로 버리는 비용과 클릭 한 번의 교환.
            if _f(form, "pf_force") != "1":
                page = _preflight_page(iid, row, form,
                                       origin=preflight_origin)
                if page:
                    return 200, page, ""
            res = _launch_or_wait(conn, iid, row, opts, prompt)
            if res.kind == "queued":
                return 200, "", _launch_loc(iid, safe_back(_f(form, "back")), look="queued")
            if res.kind != "ok":
                return res.code, ui.page("이슈", res.html + _back_card(iid), active="/issues"), ""
        finally:
            picked.close()
            if opened is not None:
                launchmode.close_answer(conn, opened)
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    # 성공 확인은 상세의 새 세션 행이 한다. back 은 상세 URL 에 실어(spec 1-5) 거기서
    # [다음으로]·저장이 원래 목록(필터 포함)으로 돌아가게 한다 — 없으면 종전과 같다.
    return 200, "", detail_loc(iid, safe_back(_f(form, "back")))


def _covered(conn, iid, since, *, undo=False):
    """뜬 세션이 읽을 것을 걷는다(`farwait.covered`, 이슈 #20676). 띄우기 시작한 때(`since`) 뒤에 온 답은 새 세션이 못 읽었을 수 있어 남긴다. **세션 행을 적은
    뒤에** 부른다: 먼저 걷으면 그 틈에 옮겨 간 대화의 글(`sessionchat.raise_moved`)이 맡긴 것도 회차도 못 보고 하나를 더 띄운다. 행을 못 적었어도
    부른다(`undo` — 적다 만 것을 되돌리고) — 세션은 떠 있으니 맡긴 회차가 또 뜨면 안 된다. 예외를 안 올린다."""
    try:
        if undo and conn.in_transaction:
            conn.rollback()
        farwait.covered(conn, iid, since)
    except sqlite3.Error as e:
        print(f"[issues] #{iid} 의 맡긴 것을 못 걷었다: {e}", file=sys.stderr, flush=True)


def _mark_doing(conn, iid, row=None, auto=False, keep_decision_mark=False):
    """발사에 성공한 이슈를 '진행' 으로 옮긴다(이슈 #130 3항).

    세션이 떠 있는데 목록에서 '대기' 구획에 남아 있으면 사람이 손으로 상태를
    바꿔야 하고, 안 바꾸면 '진행' 구획이 실제로 도는 일을 못 센다. 전이는
    `tracker.update` 를 그대로 쓴다 — 첫 doing 전이의 `started_at` COALESCE
    박제(이슈 #49 일정 화면의 실적 막대가 읽는 값)와 close/reopen 이벤트
    기록이 이미 그 안에 있다.

    **이미 doing 이면 아무것도 안 한다.** 착수 시각은 `update` 의 COALESCE 가
    이미 지키지만 `updated`(마지막 손댄 시각)는 안 지킨다 — 발사마다 그 칸을
    새로 찍으면 `plan.stale_rows` 의 정체 진단이 그 이슈를 영영 못 잡는다.
    자동 재개(push 재개·이어발사)가 같은 이슈를 반복해 띄우는 경우가 정확히
    "돌기만 하고 안 끝나는" 정체이고, 그때 진단이 조용히 눈을 감는다.
    done 이었으면 전이가 곧 재열림이고, `update` 가 reopen 이벤트를 남긴다
    (다시 도는 세션이 있는데 완료로 남는 쪽이 거짓말).

    **실패해도 예외를 안 올린다** — 이 함수가 불리는 시점엔 세션이 이미 떠
    있어, 여기서 죽으면 '발사 실패' 화면이 뜨고 사람이 재발사해 중복 세션을
    만든다. 상태 한 칸은 손으로 고칠 수 있지만 중복 세션은 그렇지 않다.

    이정표·재해석·병합 once 세션(`_launch_milestone` 등)은 부르지 않는다 —
    그건 이슈를 처리하는 세션이 아니라 처리 **전** 준비라, 진행으로 옮기면
    아직 아무도 착수 안 한 이슈가 진행 구획에 선다.

    **`auto=True`(이어발사·재개)는 `hold` 를 안 덮는다**(독립 리뷰 I2).
    hold 는 사람이 답해야 풀리는 판이다. `_auto_launch` 를 부르는 자리는
    대개 발사 전에 `hold` 를 거르지만(자리 목록과 자리별 게이트는
    `tracker.launch_queue` 주석), 코드 코멘트 발사
    (`console._launch_for_comment`)는 거르지 않는다. 진입점이 여럿인 공용
    함수라 **여기 한 겹이 마지막 그물이다** — 가드가 없거나 가드를 잊은
    진입점에서도 표식만은 지킨다. 거기에 표식 소거까지 얹으면
    "왜 보류였는지"가 화면에서 증발하고, 그건 손으로 되살릴 수 있는 종류가
    아니다(무엇이 hold 였는지 기억해 내야 한다). **사람이 그 화면에서 직접
    누른 발사는 덮는다** — 보류를 보면서 발사한 것이 곧 재개 의사다.

    **`keep_decision_mark=True` 는 결정 재개 표식을 안 뗀다**(이슈 #841) — 조정
    이슈 호출(`_coord_launch`·수동 발사의 조정 갈래)이 넘긴다. 조정자는 그 이슈의
    새 세션이 아니라 이미 도는 상주 세션이라, 불렀다고 결정 답을 읽은 것이 아니다
    — 떼면 사람이 나중에 답해도 결정 재개가 표식 없음으로 접혀 답이 조정자에게 안
    간다. 조정자 호출 경로에서 조정 이슈의 표식을 떼는 것은 결정 재개의 선점
    (`batch.resume_on_decision`)뿐이다."""
    try:
        # 새 세션이 떴으니 결정 재개 표식을 뗀다(이슈 #580, 설계서 4.3 둘째) —
        # 여기가 "이 이슈에 새 세션이 떴다" 를 아는 유일한 자리다. 이미 doing
        # 이거나 auto 로 보류를 만나 이르게 돌아가는 갈래에서도 떼야 하므로
        # 이른 반환보다 앞이다.
        if not keep_decision_mark:
            tracker.claim_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
        # 판 밖 발사 대기 표식도 같이 뗀다(이슈 #768 F8) — 이 이슈가 다른
        # 경로(이슈 상세 수동 발사·승인 대기열·예약·코드 코멘트 발사)로 먼저
        # 뜨면 `handle_spawn_api`/`resume_on_slot` 을 안 거치므로 `wait:slot`
        # 이 안 지워진 채 남는다 — 세션이 이미 떠 있는데 "자리를 기다린다"는
        # 낡은 표식이 목록에 남으면 안 된다.
        tracker.claim_issue_tag(conn, iid, tracker.WAIT_SLOT_TAG)
        # 계정 여유 대기 표식도 같은 까닭으로 뗀다(이슈 #20259) — 사람이 먼저 띄우면 `resume_on_acct` 를 안 거친다.
        if any([tracker.claim_issue_tag(conn, iid, t) for t in tracker.LINE_TAGS]):
            tracker.press_forget(conn, iid)
        # 띄우지 말라고 넘긴 표식(이슈 #1481)도 뗀다 — 자동 길은 문(`launchgate`)이 막으므로 여기까지 온 발사는
        # 사람 손(이슈 상세 띄우기·결정 답·코드 코멘트·다시 띄우기)이다. 사람이 띄웠으면 그 판은 더는 사람 몫이 아니다.
        tracker.claim_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
        # 막힌 채 들어온 자기 머지의 대기도 뗀다(이슈 #20018) — 그 일을 이을 세션이 떴다. 아직 안 들어온 머지의 대기는 둔다.
        if self_merge_landed(conn, iid):
            tracker.claim_issue_tag(conn, iid, "wait:merge")
        # 위임 처분 「등록만」 판의 표식(이슈 #1963 설계 6.3)도 뗀다 — 자동 길은 `hold:no-launch` 로, 세션 손 발사는
        # `handle_session_launch` 가 막으므로 여기 온 것은 사람 손이거나 사람이 이미 판정·답한 뒤의 발사다. 사람(web)
        # 손이면 `[위임 되돌림]` 줄을 남긴다(`disposition.release_by_hand`).
        disposition.release_by_hand(conn, iid)
        # 사람이 손으로 띄운 세션이 연 이슈는 내 목록으로 옮긴다(이슈 #20259 설계 4.2) — 결정 답 재개는 같은 web 요청
        # 안의 `auto=True` 라 안 옮긴다, 세션의 `bin/console post` 는 `by_hand` 가 거른다(설계 4.2).
        if not auto and disposition.by_hand():
            tracker.set_asker(conn, iid, "me", line=tracker.ASKER_HAND_LINE)
        # 장부 없는 예약은 쓴 것으로 끝난다(이슈 #20018) — 남으면 그날 한 번 더 뜬다. 장부의 기다림은 세션이 조건을 재고 스스로 바꾼다.
        used = tracker.resv_clear(conn, iid, commit=False)
        if used:
            if used[0] > tracker.today_str():
                tracker.add_log(conn, iid, f"{resvact.BOOK_HEAD} {used[0][5:]} 예약은 그 전에 떠서 끝났다", commit=False)
            conn.commit()
        if row is None:
            row = tracker.get(conn, iid)
        if row is None or row["state"] == "doing":
            return False
        if auto and row["state"] == "hold":
            return False
        return tracker.update(conn, iid, state="doing")
    except sqlite3.Error:
        return False


def _own_session(conn, iid, bg_id):
    """폼이 보낸 bg id 가 이 이슈 소속인지 검증 — 통과해야만 subprocess 를
    돌린다. 실패하면 아무 것도 실행하지 않는다.

    두 조건을 다 본다: id **형식**(16진 8자) + 이 이슈의 `sessions_for` 목록에
    실제로 있는지. 후자만 보면 충분해 보이지만, 형식을 따로 확인해 두면 DB 행
    자체가 오염돼도(예: 수동 삽입) 셸·옵션으로 읽힐 문자열이 ssh 경계를 넘지
    못한다 — 폼 조작으로 다른 이슈·남의 세션을 종료시키는 것을 막는 것이 이
    함수의 존재 이유다. 빈 bg_id(옛 tmux 행)는 항상 거짓이다."""
    if not claude_run.is_bg_id(bg_id):
        return False
    return bg_id in {r.get("bg_id") for r in tracker.sessions_for(conn, iid)}


def _uncertain_alert(iid, title, detail, why):
    """subprocess 실패(예외·rc≠0) 공통 화면 — ssh 왕복 실패는 '실행 안 됐다'와
    구분이 안 된다. 성공을 단언하지 않고 확인 방법을 안내한다(발사 핸들러의
    '떴는지 알 수 없다' 판단과 같다)."""
    return 200, ui.page("이슈", ui.alert(title, detail, why) + _back_card(iid),
                        active="/issues"), ""


def _stop_and_withdraw(iid, bg_id, stop=None):
    """세션을 끄고 그 세션으로 갈 들고 있던 글을 거둔다 → `stop(bg_id)`(기본 `dispatch.stop_session`)의 답. 패널의 끄기(`sessionacts`)와 같다 — 끄는 동안
    글이 나가면 방금 끈 세션을 깨우므로 넘기는 자리(`chathold.lock`)를 잡고 끈다. 못 껐으면 글은 그대로다."""
    import chathold                # 늦은 import
    import sessionctl
    numbers = [iid]
    try:
        conn = tracker.connect()
        try:
            numbers = tracker.talk_ids(conn, iid)       # 팀으로 올리기 전 번호의 글도 이 세션에 간다
        finally:
            conn.close()
    except sqlite3.Error as e:
        print(f"[session] #{iid} 의 번호를 못 읽었다 — {e}", file=sys.stderr, flush=True)
    with chathold.locks(numbers):
        sids = set()
        try:
            conn = tracker.connect()
            try:
                sids = {r["claude_sid"] for r in tracker.sessions_for(conn, iid) if r["bg_id"] == bg_id and r["claude_sid"]}
            finally:
                conn.close()
            sids |= {r["sid"] for r in sessguard.registry_rows() if r.get("bg") == bg_id and r.get("sid")}
        except (sqlite3.Error, sessguard.RegistryError) as e:
            print(f"[session] {bg_id} 의 세션 id 를 못 읽었다 — {e}", file=sys.stderr, flush=True)
        pc = sessguard.where(bg=bg_id)[0]
        ok, out = (stop or dispatch.stop_session)(bg_id)
        if ok:
            try:
                conn = tracker.connect()
                try:
                    for sid in sids:
                        sessionctl.withdraw_killed(conn, sessionctl.held_chats(conn, iid, sid))
                        sessionctl.clear(sid, pc)
                        sessionchat.end_grace(sid)
                finally:
                    conn.close()
            except Exception as e:  # noqa: BLE001 — 끄기는 됐다
                print(f"[session] {bg_id} 로 갈 글을 못 거뒀다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return ok, out


def handle_session_kill(iid, form):
    """세션 종료. 확인은 폼 onsubmit(🗑 삭제 버튼과 같은 관례)이 맡고, 서버는
    대상 검증만 반복한다 — confirm() 은 클라이언트 JS 라 폼 조작으로 우회될
    수 있고, 그 경우를 막는 것이 결국 _own_session 이다."""
    bg_id = _f(form, "bg_id")
    try:
        conn = tracker.connect()
        try:
            allowed = _own_session(conn, iid, bg_id)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _db_fail(e)
    if not allowed:
        return 200, ui.page("이슈", ui.alert(
            "대상 세션이 아니다", f"'{bg_id}' 은 이 이슈의 세션이 아니다",
            "다른 이슈·남의 세션은 여기서 건드릴 수 없다")
            + _back_card(iid), active="/issues"), ""
    try:
        away = sessguard.elsewhere_answer(bg=bg_id)
        if away:                # 다른 PC 의 세션(이슈 #20676) — 끄기 요청을 보내지 않는다
            return away[0], ui.page("이슈", ui.alert("끄지 않았다", away[1]["error"], "") + _back_card(iid), active="/issues"), ""
        if sessguard.terminal_bg(bg_id):
            return 409, ui.page("이슈", ui.alert(dispatch.TERMINAL_KEEP, f"{bg_id} 은 사람 터미널에 켜져 있다", "그 터미널에서 끝낸다")
                                + _back_card(iid), active="/issues"), ""
        ok, out = _stop_and_withdraw(iid, bg_id)
        if not ok:
            # rc=0 + "No job matching …" 도 여기로 온다 — 이미 끝난 세션이라는
            # 뜻이지, 종료에 성공했다는 뜻이 아니다.
            return _uncertain_alert(iid, "종료됐는지 알 수 없다",
                                    out or "(출력 없음)", "세션 목록에서 확인해라")
    except Exception as e:  # noqa: BLE001 — 종료됐는지 알 수 없는 상태를 그대로 말한다
        return _uncertain_alert(iid, "종료됐는지 알 수 없다",
                                str(e) or e.__class__.__name__, "세션 목록에서 확인해라")
    return 200, "", f"/issues/{iid}"


# ---------------------------------------------------- JSON API (이슈 #189 6항)
# 세션·스크립트가 이슈 **필드**를 읽고 부분 갱신하는 계약(bin/issue 가 부른다).
# 판 경계는 필드 CRUD 까지다(원 요건의 실례가 "제목 수정 불가") — 상태 전이의
# 부수효과(선행 해제 알림·리포트 게이트)는 close/state 전용 경로가 정본이고,
# 여기의 state 변경은 tracker.update 의 전이 기록(prev_state)만 탄다.

# 조회로 내는 필드 — row 전체를 내지 않는 이유: owner_hint 같은 내부 재료가
# 계약에 섞이면 화면 리팩토링이 API 호환성에 볼모잡힌다.
API_FIELDS = ("id", "title", "body", "state", "prio", "kind", "tags", "due",
              "today_on", "promised", "done_at", "created", "updated", "rank",
              "pinned", "requester", "channel", "size", "sessions", "owner",
              "maint", "support_url", "launch_model", "launch_effort",
              "is_req", "req_id", "recipient")

# 갱신을 받는 필드 — bin/issue set 의 플래그와 1:1(판 경계 그대로).
# size·owner(이슈 #703)도 tracker.update 의 _EDITABLE 안이라 그대로 통과한다
# — owner='claude' 를 web 이 아닌 곳에서 보내면 update() 안 게이트가 접는다.
# dep 은 여기 없다 — issue_dep 행이라 handle_api_update 가 따로 받는다.
API_SET_FIELDS = ("title", "body", "state", "prio", "tags", "due", "promised",
                  "maint", "support_url", "size", "owner")


def handle_summary(iid, form):
    """POST /issues/<id>/summary — 「요약설명」 버튼(이슈 #552).

    행을 열고 데몬 스레드를 띄운 뒤 **기다리지 않고** 상세의 요약설명(`#summary`)으로
    302 한다. 이미 살아 있는 요약이 있거나('busy') 스레드를 못 띄웠어도('spawn')
    같은 자리로 돌아간다 — 카드가 진행 중·실패를 그대로 보인다. 없는 이슈만 404."""
    back = safe_back(_f(form, "back"))
    try:
        _sid, why = issue_summary.request(iid)
    except sqlite3.Error as e:
        return _db_fail(e)
    if why == "missing":
        return 404, ui.page("이슈", ui.empty("없는 이슈다"), active="/issues"), ""
    return 200, "", detail_loc(iid, back) + "#summary"


def _api_row(row, *, with_body=True):
    out = {k: row[k] for k in API_FIELDS if k in row.keys()}
    if not with_body:
        out.pop("body", None)
    return out


def _json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False)


def handle_api_show(iid):
    """GET /api/issues/<id> — 이슈 한 건 JSON. (code, json 문자열).
    `summary` 는 최신 done 요약(이슈 #552, `issue_summary.api_field`) 또는 null."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            summary = issue_summary.api_field(conn, iid) if row else None
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    if row is None:
        return _json(404, {"error": f"없는 이슈다: #{iid}"})
    out = _api_row(row)
    out["summary"] = summary
    return _json(200, out)


def relay_chain_root(conn, iid):
    """이어달리기 이름의 사슬 출발 이슈 번호(이슈 #1225) — `issue_task` 뷰에서 parent_id 로 시작점까지 올라간다
    (순환은 그 자리에서 멈춤). 부모가 없으면 자기 번호다 — 제목 `[k/n]` 만 있는 홀로 이슈도 출발 번호가 선다. 부모가 일반
    대화면 거기서 멈춘다(`tracker.chain_root_id` 와 같다) — 대화는 이슈 사슬의 출발점이 아니다."""
    root, seen = int(iid), {int(iid)}
    while True:
        r = conn.execute("SELECT parent_id FROM issue_task WHERE id=?", (root,)).fetchone()
        if r is None or r[0] is None or r[0] in seen or tracker.is_chat(tracker.get(conn, r[0])):
            return root
        root = r[0]
        seen.add(root)


def relay_chain_pos(conn, iid):
    """이어달리기 이름의 사슬 위치 (k, n) — 2단 이상일 때만, 아니면 None(이슈 #1212). 없는 이슈도 None.

    main 의 `relay.issue_facts`(#1208/#1212)가 DB 를 직접 읽어 세던 셈을 **그대로** 옮겼다 — relay 는 DB 를 열지
    않으므로(이슈 #1159) 관제소가 센다. `issue_task` 뷰에서 parent_id 로 시작점까지 올라가(순환은 그 자리에서 멈춤)
    id 순 깊이 우선으로 센다(출발점 포함). 제목 `[k/n]` 의 우선은 부르는 쪽 `issue_display` 몫이라 여기선 안 본다.
    일반 대화에는 사슬이 없어 늘 None 이다."""
    if tracker.is_chat(tracker.get(conn, int(iid))):
        return None
    order, stack = [], [relay_chain_root(conn, iid)]
    while stack:
        cid = stack.pop()
        if cid in order:
            continue
        order.append(cid)
        kids = [k for (k,) in conn.execute(
            "SELECT id FROM issue_task WHERE parent_id=? ORDER BY id", (cid,))]
        stack.extend(reversed(kids))
    return (order.index(int(iid)) + 1, len(order)) if len(order) >= 2 else None


def handle_api_relay_facts(iid):
    """GET /api/issues/<id>/relay-facts — handoff-relay 이름 짓기용
    `{"title", "pos": [k, n] | null, "root": R, "next_name": "<이름>", "pan": [k, n, "<판 제목>"] | null}`
    (이슈 #1212, 출발 번호 `root` 는 #1225, `next_name`·`pan` 은 #1994).
    `next_name` 은 이 이슈에 지금 새 세션을 띄우면 붙일 `claude --name`(`_session_display` 값 그대로) — 이어달리기가
    이것을 쓰면 관제소 발사와 같은 회차·판 꼴이 된다. `pan` 은 판 장부의 지금 판(`_current_pan`), 없으면 null.
    `bin/relay-guard facts <N>` 이 부른다. 없는 이슈와 조각(`issue_live` 뷰 밖)은 404. 일반 대화도 인계하므로 준다(이슈 #20544)."""
    try:
        conn = tracker.connect()
        try:
            row = conn.execute("SELECT title FROM issue_live WHERE id=?", (iid,)).fetchone()
            pos = relay_chain_pos(conn, iid) if row is not None else None
            root = relay_chain_root(conn, iid) if row is not None else None
            # 대화의 본문은 사람의 첫 글이라 그 속 판 장부는 제 것이 아니다
            pan = _current_pan(conn, iid) if row is not None and not tracker.is_chat(tracker.get(conn, iid)) else None
            name = _session_display(conn, iid, row[0] or "") if row is not None else ""
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    if row is None:
        return _json(404, {"error": f"없는 이슈다: #{iid}"})
    return _json(200, {"title": row[0] or "", "pos": list(pos) if pos else None, "root": root,
                       "next_name": name, "pan": list(pan) if pan else None})


def handle_api_chain(iid):
    """GET /api/issues/<id>/chain — 그 이슈가 속한 사슬의 상태 JSON(`chain_state.build`, 이슈 #1947).
    `bin/chain <N>` 이 부른다. 읽기 전용이고 세션 레지스트리는 여기서 실제로 읽는다. 없는 이슈는 404."""
    try:
        conn = tracker.connect()
        try:
            out = chain_state.build(conn, iid, work=True)        # `work` 키(이슈 #20134 판 B)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    if out is None:
        return _json(404, {"error": f"없는 이슈다: #{iid}"})
    return _json(200, out)


def handle_api_chains():
    """GET /api/chains — 열린 사슬 목록 `{"chains": [...]}`(`chain_state.open_chains`, 이슈 #1947). `bin/chain` 이 부른다."""
    try:
        conn = tracker.connect()
        try:
            chains = chain_state.open_chains(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    return _json(200, {"chains": chains})


def handle_api_req_digest(iid):
    """GET /api/issues/<id>/req-digest — 요건 하나를 평문 한 장으로 묶어 낸다(이슈 #1556, `bin/req-digest`).
    (code, 평문). 요건이 아니거나 없으면 404 — 달린 이슈 번호로 묻는 사람은 요건 번호를 알려 주는 문장을 받는다."""
    try:
        conn = tracker.connect()
        try:
            try:
                return 200, requirement.digest(conn, iid)
            except ValueError:
                row = tracker.get(conn, iid)
                up = requirement.req_of(row)
                hint = f" — 이 이슈가 달린 요건은 #{up} 이다" if up is not None and row and not row["is_req"] else ""
                return 404, f"요건이 아니다: #{iid}{hint}"
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"DB 오류: {e}"


def handle_api_req_context(iid):
    """GET /api/issues/<id>/req-context — 그 이슈가 속한 요건의 맥락 JSON(이슈 #1556). 요건에 안 속하면 404.

    `scoped` 는 그 이슈에 합격선(구획이나 판 장부, `same_issue_track`)이 있나다(이슈 #1975) — `requirement` 가
    `issues` 를 import 하지 않아 여기서 채운다."""
    try:
        conn = tracker.connect()
        try:
            ctx = requirement.context(conn, iid)
            if ctx is not None:
                ctx["scoped"] = same_issue_track(tracker.get(conn, iid)["body"])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    if ctx is None:
        return _json(404, {"error": f"요건에 속하지 않는 이슈다: #{iid}"})
    return _json(200, ctx)


def handle_req_check_api(iid, data):
    """POST /issues/<id>/req-check — 받는 사람 점검 결과를 그 이슈의 첨부로 남기고 요건에 로그 한 줄을 남긴다
    (이슈 #1975, CLI `bin/req-check record`). 헤더 토큰 + raw JSON 본문, 평문 응답.

    첨부 이름은 `requirement.CHECK_FILE`, 설명은 기록하는 순간 합격선(`same_issue_track`)이 있으면
    `CHECK_NOTE_AFTER`, 없으면 `CHECK_NOTE_BEFORE` 다. 물음 0개는 그 요건에 앞서 답한 물음이 있을 때만 받는다.
    요건에 안 속하면 404 로 req-context 와 같은 말을 낸다 — CLI 가 그 말로 가른다."""
    if not data:
        return 400, "본문이 비었다 — 아무것도 남기지 않았다"
    if len(data) > requirement.CHECK_MAX_BYTES:
        return 413, (f"점검 결과가 {len(data)}B 다 — 상한 {requirement.CHECK_MAX_BYTES}B,"
                     " 아무것도 남기지 않았다")
    warn = ""
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            rid = requirement.req_of(row)
            if rid is None or tracker.get(conn, rid) is None:
                return 404, f"요건에 속하지 않는 이슈다: #{iid}"
            why = requirement.check_result(data, allow_empty=bool(requirement.answered(conn, rid)))
            if why:
                return 400, why
            scoped = same_issue_track(row["body"])
            note = requirement.CHECK_NOTE_AFTER if scoped else requirement.CHECK_NOTE_BEFORE
            try:
                fid = issue_file.save(conn, iid, requirement.CHECK_FILE, data, note=note)
            except issue_file.PartialSave as e:
                return 500, (f"저장 실패 — 첨부 목록에 빈 행이 남았을 수 있다({e or '롤백 실패'})."
                             " 내려받기가 안 되는 첨부가 보이면 지우고 다시 남겨라")
            except OSError as e:
                return 500, f"저장 실패: {e or e.__class__.__name__}"
            if fid is None:                       # 그 사이 이슈가 사라졌다
                return 404, f"요건에 속하지 않는 이슈다: #{iid}"
            line = requirement.check_log_line(data, iid, scoped)
            # 첨부는 이미 남았다 — 로그 한 줄 실패로 500 을 내면 다시 남겨 기록이 둘이 되고 회차가 상한에 일찍 닿는다.
            try:
                tracker.add_log(conn, rid, line)
            except sqlite3.Error as e:
                print(f"issues: #{iid} 점검 기록 {fid} 의 요건 #{rid} 로그 실패: {e}", file=sys.stderr)
                warn = f"warn: 요건 #{rid} 로그를 남기지 못했다({e}) — 첨부는 남았다, 다시 남기지 마라"
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장 실패: {e}"
    out = [f"recorded #{iid} — {note} · 첨부 {fid} · 요건 #{rid}: {line}"]
    if warn:
        out.append(warn)
    return 200, "\n".join(out)


def handle_api_said(iid):
    """GET /api/issues/<id>/said — 이 이슈가 사람 말과 다르게 한 것과 처리를 안 남긴 말의 수(이슈 #20836). `diff-report` 가 리포트의
    「시킨 말과 다르게 한 것」 절을 그리며 읽는다 — `diff-report` 는 다른 머신에서도 돌아 DB 를 못 읽는다."""
    import said
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return _json(404, {"error": f"없는 이슈다: #{iid}"})
            got = {"off": said.listed(conn, iid), "bare": len(said.bare(conn, iid))}
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    return _json(200, got)


def handle_api_decision_graph(iid, fold="open", said=""):
    """GET /api/issues/<id>/decision-graph — 결정 흐름 조각(이슈 #457).

    **JSON 데이터가 아니라 렌더된 조각을 낸다.** diff-report 는 워크트리·다른
    머신에서도 도는데 `tracker.db` 는 타워에만 있어 DB 를 직접 못 읽는다(spec §3.3).
    그릴 것이 없으면 204 다 — 404 로 내면 부르는 쪽이 '이슈가 없다'와 '그릴 게
    없다'를 못 가른다(전자는 버그, 후자는 정상이다)."""
    if fold not in ("open", "closed"):
        return _json(400, {"error": f"모르는 fold 다: {fold!r} (허용: open, closed)"})
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return _json(404, {"error": f"없는 이슈다: #{iid}"})
            frag = decision_graph.fragment(conn, iid, fold=fold, skip_said=said == "out")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    if frag is None:
        return 204, ""
    return _json(200, frag)


def handle_api_list(state="", title=""):
    """GET /api/issues[?state=][&title=] — 목록 JSON. `title` 을 주면 제목으로 찾은 것 전부다(`tracker.title_search`). body 는 뺀다(한 건 조회가 낸다 —
    목록에 실으면 본문 몇 개로 응답이 수백 KB 가 된다)."""
    state = (state or "").strip()
    if state and state not in tracker.STATES:
        return _json(400, {"error": f"모르는 state 다: {state!r} "
                                    f"(허용: {', '.join(tracker.STATES)})"})
    try:
        conn = tracker.connect()
        try:
            rows = (tracker.title_search(conn, title, state or None) if title
                    else tracker.list_issues(conn, state=state or None))
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    return _json(200, [_api_row(r, with_body=False) for r in rows])


def _assignee_refusal(conn, iid, login):
    """담당 고르기의 거절 사유(이슈 #2294 판 C 3.9) — 통과면 ''. 팀 번호대가 아니면 「개인 이슈는 담당을 두지 않는다」,
    값이 비지 않았는데 켜진 팀 사람(`team_person.disabled=0`)이 아니면 「팀 사람이 아니다: <값>」.
    세션 출처(세션 머리가 실렸거나 출처가 `session`)가 남이 맡은 담당을 나(`team.login`)로 바꾸면 「세션은 남의 담당을
    가져오지 못한다」(이슈 #2294 판 D Q5b) — 막는 것은 「남 → 나」 하나다. 「빈 값 → 나」는 받고, 세션의 다른 변경은
    지금처럼 지난다."""
    if not teamrange.is_team_id(conn, "issue", iid):
        return "개인 이슈는 담당을 두지 않는다"
    if login and not conn.execute("SELECT 1 FROM team_person WHERE login=? AND disabled=0", (login,)).fetchone():
        return f"팀 사람이 아니다: {login}"
    kind, _detail, session = tracker.src_planted()
    if session or kind == "session":
        cur = (tracker.get(conn, iid) or {}).get("assignee") or ""
        me = tracker.setting_get(conn, "team.login")
        if cur and cur != login and login == me:
            return f"세션은 남의 담당을 가져오지 못한다(담당 {cur}) — 사람이 콘솔에서 바꾼다"
    return ""


@tracker.manual_entry
def handle_api_update(iid, form):
    """POST /api/issues/<id> — 부분 갱신. **온 키만** tracker.update 로 넘긴다
    (폼 화면 handle_update 는 폼의 전 필드를 늘 다시 쓰는 계약이라 재사용하면
    안 온 필드가 빈 값으로 덮인다 — next/date 안전망과 같은 사고 유형).
    성공 응답은 갱신 후 행 JSON — 호출자가 결과를 다시 조회할 필요가 없다.

    `dep`(이슈 #703, `bin/issue set --dep`)은 issue 행 컬럼이 아니라
    issue_dep 행이라 API_SET_FIELDS 밖에서 따로 받는다 — 쉼표로 여러 개,
    `#` 접두는 벗겨 `tracker.add_dep` 을 하나씩 부른다. `add_dep` 은
    순환·자기참조·done 을 이미 거절하므로 여기서 새로 검사하지 않는다.

    **형식 검증을 전부 먼저 끝내고 나서 적용한다** — 한 파트씩 검증·적용을
    번갈아 하면 `dep=367,abc` 에서 367 이 이미 `add_dep` 으로 적용(커밋)된
    뒤에야 abc 의 형식 오류가 잡힌다(실측: 그렇게 짰다가 격리 DB 테스트가
    "없는 이슈다: #367" 을 냈다 — 367 이 진짜로 적용 시도됐다는 뜻이다).
    dep 을 필드 갱신보다 **먼저** 처리하는 이유는 별개다 — `add_dep`·
    `tracker.update` 는 각자 즉시 커밋이라 둘을 묶는 트랜잭션이 없다. 순서를
    이렇게 두면 흔한 실수(형식이 잘못된 `--dep`)가 다른 필드 갱신까지 커밋한
    뒤 400 을 내는 모양은 피한다 — `add_dep` 자신의 거절(순환·자기참조·done)
    이 여러 dep 중 일부만 미적용으로 남기는 경우까지는 못 막는다.

    **미룬 결함(수리 라운드 2, 독립 리뷰가 지목·컨트롤러가 이번 판에선 보류)**:
    dep 이 여럿이고 그중 나중 것이 거절되면, 앞선 dep 은 이미 `add_dep`으로
    커밋된 채 이 함수가 그 400 을 낸다 — 그 순간 같은 요청에 실린 `fields`
    (예: `owner`)는 `tracker.update` 를 아예 타지 않는다. dep 일부 적용 +
    owner 미적용 + 400 이 한 응답에 같이 나올 수 있다는 뜻이다. 동작은
    안 바꿨다 — 여기 사실만 적는다.

    **열린 이슈를 done 으로 바꾸는 요청은 400 이다(이슈 #1488)** — 닫기 게이트(리포트 0건·
    미응답 결정·종료 유형·판 밖 등록 물음)는 `handle_close_api`(`issue-close`)에만 산다. 이
    부분 갱신이 `state=done` 을 그대로 `tracker.update` 에 넘기면 그 게이트를 전부 건너뛰었다
    (재현: 리포트 0건·미응답 결정 1건 이슈가 200 으로 done). 게이트를 여기에 한 벌 더 두지 않고
    거절하는 이유는 둘이 갈라지기 때문이다 — 닫는 길은 하나로 남긴다. 이미 done 인 이슈에 같은
    값을 보내는 요청은 닫기가 아니라 통과한다(close 재시도와 같은 멱등). 사람 화면의 완료
    길(상태 폼·사이드바·편집 폼)은 이 경로가 아니라 영향이 없다. 그물 `tests/test_issue1488.py`.

    **세션이 보류로 바꾸는 요청은 409 다**(이슈 #20018, `_session_hold_refusal`) — 다른 칸도 쓰지 않는다. 세션 머리가 빈 사람
    터미널의 `issue set --state hold` 는 그대로 된다."""
    fields = {k: _f(form, k) for k in API_SET_FIELDS if k in form}
    # 판에 정한 발사 옵션(이슈 #1400, `bin/issue set --model --effort`) — `-` 가 지우기라 API_SET_FIELDS 처럼
    # 그대로 넘기지 않고 `launch_preset_fields` 로 바꾼다. 목록 밖이면 무엇이 틀렸는지 한 줄로 400 이다.
    lm = _f(form, "launch_model") if "launch_model" in form else ""
    le = _f(form, "launch_effort") if "launch_effort" in form else ""
    if lm or le:
        preset, bad = launch_preset_fields(lm, le)
        if bad:
            return _json(400, {"error": f"저장 거절 — {bad}"})
        fields.update(preset)
    dep_raw = _f(form, "dep") if "dep" in form else None
    # 프로젝트 연결(이슈 #2294 판 C 3.6, `bin/issue set --project <키,키>`) — 쉼표로 이은 키(또는 id) 목록으로 **통째
    # 바꾼다**(빈 값은 전부 해제). issue 행 칸이 아니라 issue_project 행이라 dep 처럼 따로 받는다.
    proj_raw = _f(form, "projects") if "projects" in form else None
    # 담당(이슈 #2294 판 C 3.9, `bin/issue set --assignee <아이디>`) — 팀 이슈만, 값은 켜진 팀 사람이거나 빈 값.
    assignee = _f(form, "assignee").strip() if "assignee" in form else None
    if not fields and dep_raw is None and proj_raw is None and assignee is None:
        return _json(400, {"error": "갱신할 필드가 없다 — "
                                    f"허용: {', '.join(API_SET_FIELDS)}, dep, projects, assignee"})
    dep_ids = []
    if dep_raw is not None:
        for part in dep_raw.split(","):
            part = part.strip().lstrip("#")
            if not part:
                continue
            if not part.isdigit():
                return _json(400, {"error": f"--dep 은 이슈 번호다: {part}"})
            dep_ids.append(int(part))
    try:
        conn = tracker.connect()
        try:
            cur = tracker.get(conn, iid)
            if cur is None:
                return _json(404, {"error": f"없는 이슈다: #{iid}"})
            if fields.get("state") == "done" and cur["state"] != "done":
                # dep·다른 필드를 적용하기 전에 거절한다 — 일부만 커밋된 채 400 을 내지 않게.
                bin_ = cli_bin_for(auth.current())
                return _json(400, {"error": (
                    f"상태 done 은 부분 갱신(issue set)으로 못 바꾼다 — #{iid} 를 닫지 않았다. "
                    "닫기는 리포트·미응답 결정·종료 유형 게이트를 거치는 issue-close 가 정본이다:\n"
                    f'  {bin_}/issue-close {iid} "<한 줄 요약>" --end <완료|절단|인계>')})
            if why := _session_hold_refusal(iid, cur["state"], fields.get("state")):
                return _json(409, {"error": why})
            if ("tags" in fields and disposition.is_held(cur) and not disposition.by_hand()
                    and disposition.HOLD_TAG not in tracker.norm_tags(fields["tags"]).split(",")):
                # 「위임대기」 표식을 떼면 띄움 막기를 비껴간다(이슈 #1963) — 떼는 것은 아침 「위임대기 풀기」와 사람
                # 손(되돌림)뿐이다. 사람 손이 아닌 갱신(CLI·세션 호출)은 dep·다른 필드까지 아무것도 안 쓰고 거절한다.
                return _json(409, {"error": (
                    f"태그 {disposition.HOLD_TAG} 는 issue set 으로 못 뗀다 — {disposition.session_refusal(iid)} "
                    f"{disposition.SESSION_REFUSAL_HINT}")})
            pids = None
            if proj_raw is not None:
                pids, why = project_ids_of(conn, [proj_raw])
                if why:
                    return _json(400, {"error": why})        # 아무것도 적용하기 전에 거절한다
            if assignee is not None:
                why = _assignee_refusal(conn, iid, assignee)
                if why:
                    return _json(400, {"error": why})        # 아무것도 적용하기 전에 거절한다
                fields["assignee"] = assignee
            team_was = tracker.team_was(conn, iid)
            for dep_id in dep_ids:
                err = tracker.add_dep(conn, iid, dep_id)
                if err:
                    return _json(400, {"error": err})
            if fields and not tracker.update(conn, iid, **fields):
                # tracker.update 는 전부-또는-전무 — 사용자가 소스를 안 파도
                # 되게 값 도메인을 응답에 그대로 싣는다(독립 리뷰 Important 2).
                return _json(400, {
                    "error": "저장 거절 — 값 도메인을 봐라",
                    "fields": sorted(fields),
                    "domains": {"state": list(tracker.STATES),
                                "prio": list(tracker.PRIOS),
                                "support_url": "https?://…"}})
            if pids is not None and not tracker.set_issue_projects(conn, iid, pids):
                return _json(400, {"error": "프로젝트를 잇지 못했다 — 그새 프로젝트가 지워졌을 수 있다"})
            tracker.team_gained(conn, iid, team_was)
            # 선행을 건 순간 기다릴 머지가 이미 착지했으면 태그는 두고 띄우는 길을 알린다(이슈 #1795, 재리뷰 N1).
            note = _landed_merge_wait_note(conn, iid, cli_bin_for(auth.current())) if dep_ids else ""
            row = tracker.get(conn, iid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    return _json(200, {**_api_row(row), "note": note} if note else _api_row(row))


def _attach_core(iid, bg_id, origin, detach, told_pc="", pc=""):
    """`POST /issues/<id>/attach` 의 알맹이 — **사실을 dict 로** 낸다(이슈 #378).

    반환:
        {"code":    200 | 400 | 404 | 409 | 500,
         "msg":     사람이 읽을 한 줄(평문 입구가 그대로 낸다),
         "primary": 주 이슈 번호 | None,
         "renamed": True(고쳤다) | False(못 고쳤다) | None(시도 안 했다)}

    **문구가 아니라 dict 인 이유:** 화면 입구(Task 8 `handle_attach_form`)는
    평문을 버리고 302 만 낸다. 이름 고치기 실패를 `msg` 꼬리에만 담으면 화면
    사용자는 「붙었다」만 보고 이름이 안 붙은 사실을 알 길이 없다.
    `handle_close_api` 는 줄 접두어를 파싱하는 계약이지만 그건 **셸**이 읽는
    자리고, 여기 둘째 소비자는 같은 파이썬 안이라 문자열로 왕복할 이유가 없다
    — `_api_row`/`_json`(사실 → dict → 표현)과 같은 갈래로 둔다.

    **`renamed` 는 3값이다.** False(「고치려 했는데 못 고쳤다」)와 None(「고칠
    일이 없었다」 — 거절)을 합치면 화면 입구가 거절마다 실패 표시를 실어 있지도
    않은 실패를 띄운다. **떼기도 이름을 고친다** — 남은 주 이슈를 따라가거나
    (`rename_session`), 남은 것이 없으면 접두를 내린다(`strip_issue_tag`).
    그래서 떼기의 `renamed` 는 None 이 아니라 True/False 다.

    붙이기는 **세션 존재를 확인한 뒤에만** 한다: 못 찾으면 404 다. id8 은 세션
    uuid 앞 8자라 재사용이 원리적으로 가능해, 확인 없이 붙이면 반년 전 세션과
    같은 id 로 뜬 남의 세션이 이 이슈의 이력에 실린다.

    조각(kind='idea')도 여기서 거른다 — `tracker.attach_session` 머리말이 이
    호출자를 지목해 사전 확인을 맡긴다(저쪽 `None` 은 마지막 방어선일 뿐이고,
    그대로 두면 아무것도 안 붙은 채 200 「붙였다」가 나간다).

    `pc` 는 부르는 쪽이 아는 그 세션의 PC 다(`relay_inherit`, 이슈 #20676) — 거울에 아직 없는 세션도 붙인다.

    `origin` 은 **닫힌 어휘**다(`tracker.ATTACH_ORIGINS`, spec §2.1). 쿼리
    문자열이 그대로 DB 로 가던 자리라, `origin=launch` 하나면 손으로 띄운
    세션이 자동 회수 대상·판정 큐·`last_launch_session` 에 들어가 그 이슈의
    자동발사가 조용히 꺼졌다 — 게다가 `detach_session` 이 발사분을 안 떼
    제품의 도구로는 되돌릴 수도 없다. 쓰기 지점이 여기 하나뿐이니 검사도
    여기 하나면 된다(400)."""
    if not detach and origin and origin not in tracker.ATTACH_ORIGINS:
        return dict(
            code=400, primary=None, renamed=None,
            msg=(f"모르는 출처 '{origin}' — 붙이기가 받는 값은 "
                 f"{' · '.join(tracker.ATTACH_ORIGINS)} 다"
                 " ('launch' 는 관제소 발사분 전용이라 여기선 못 쓴다)"))
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, int(iid))
            if row is None:
                return dict(code=404, msg=f"이슈 #{iid} 가 없다",
                            primary=None, renamed=None)
            if detach:
                # 조각 검사 앞에 둔다 — 붙은 것을 떼는 데까지 kind 를 따질
                # 이유가 없다(승격이 되돌려져도 청소는 돼야 한다).
                n = tracker.detach_session(conn, bg_id, int(iid))
                if not n:
                    return dict(
                        code=404, primary=None, renamed=None,
                        msg=f"#{iid} 에 붙은 세션 {bg_id} 가 없다(발사분은 못 뗀다)")
                # 뗀 뒤에도 **이름은 따라가야 한다.** 여기서 바로 돌려보내면
                # 세션 목록이 방금 뗀 이슈를 계속 가리켜, 두 표시면이 서로
                # 다른 이슈를 말한다(spec §2.3 ③ 은 목록의 `#N` 을 합격선에
                # 넣었다). 파일 쓰기는 붙이기와 같이 연결을 놓은 뒤에 한다.
                left = tracker.issues_of_session(conn, bg_id)
                primary = left[0]["issue_id"] if left else None
                chat_name = _chat_session_name(conn, primary)
            elif row.get("kind") == "idea":
                return dict(
                    code=404, primary=None, renamed=None,
                    msg=f"#{iid} 는 조각이다 — 이슈로 승격한 뒤에 붙여라")
            else:
                try:
                    # `dispatch.agents()` 는 **목록**이고 `session_meta` 는
                    # id8 로 찾는 dict 를 받는다 — `issues.py:4263`·
                    # `console.py:723` 과 같은 관용구로 여기서 뒤집는다.
                    # 안 뒤집으면 살아 있는 세션이 하나라도 있는 순간
                    # `(agents or {}).get(...)` 이 AttributeError 로 죽어
                    # **붙이기가 통째로 500** 이 된다(실측 2026-09-07: 타워에
                    # 도는 세션 5건 → 라이브에서는 늘 이 갈래다. 테스트가
                    # 초록이었던 이유는 conftest 가 `dispatch.agents` 를
                    # 예외로 막아 언제나 아래 except 로 떨어졌기 때문이다).
                    agents = {a["id"]: a for a in dispatch.agents()}
                except Exception:                               # noqa: BLE001
                    agents = {}
                meta, at = claude_run.session_meta(bg_id, agents), None
                if meta is None and (pc or _told_by_itself(conn, bg_id, told_pc)):
                    meta, at = {"sid": "", "name": "", "started": ""}, pc or told_pc
                if meta is None:
                    return dict(
                        code=404, primary=None, renamed=None,
                        msg=(f"세션 {bg_id} 를 못 찾았다 — 도는 세션 목록에도, "
                             f"~/.claude/jobs/{bg_id} 에도 7일 안에 시작한"
                             " 기록으로는 없다"))
                if tracker.attach_session(conn, int(iid), bg_id, meta,
                                          origin=(origin or "attach"),
                                          pc=sessguard.row_pc(meta.get("sid") or "", bg_id) if at is None else at) is None:
                    # 위 두 검사를 지나고도 None 이면 그 사이 이슈가 바뀐 것이다.
                    return dict(
                        code=409, primary=None, renamed=None,
                        msg=f"#{iid} 에 못 붙였다 — 그 사이 이슈가 지워졌거나"
                            " 조각이 됐다")
                linked = tracker.issues_of_session(conn, bg_id)
                primary = linked[0]["issue_id"] if linked else int(iid)
                chat_name = _chat_session_name(conn, primary)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return dict(code=500, msg=f"저장하지 못했다: {e}",
                    primary=None, renamed=None)
    # 이름 고치기는 DB 밖(파일)이라 연결을 놓은 뒤에 한다 — 실패해도 붙이기·
    # 떼기는 이미 남았다(`claude_run` 쪽이 예외를 삼키고 False 를 낸다).
    # 이름이 없는 구동기의 세션은 붙이고 떼기만 한다(`renamed=None`, 이슈 #20632). 주인을 못 물으면 고쳐 보고 결과를 말한다
    named = driver.shows(bg_id, "rename", True)
    if detach:
        # 남은 것이 있으면 **새 주 이슈**를 따라가고, 없으면 접두를 내린다.
        renamed = bool(_name_session(bg_id, primary, chat_name) if primary
                       else claude_run.strip_issue_tag(bg_id)) if named else None
        tail = f" (세션 이름은 못 고쳤다 — 떼기는 됐다{_far_name_why(bg_id)})" if renamed is False else ""
        head = f"뗐다 — #{iid} · {bg_id}"
        return dict(code=200, primary=primary, renamed=renamed,
                    msg=(head + (f" · 주 이슈 #{primary}" if primary
                                 else " · 남은 이슈 없다") + tail))
    renamed = _name_session(bg_id, primary, chat_name) if named else None
    tail = f" (세션 이름은 못 고쳤다 — 연결은 됐다{_far_name_why(bg_id)})" if renamed is False else ""
    return dict(code=200, primary=primary, renamed=renamed,
                msg=(f"붙였다 — #{iid} 「{row['title']}」 · {bg_id} · "
                     f"주 이슈 #{primary}{tail}"))


def _chat_session_name(conn, primary):
    """주로 붙은 것이 일반 대화(이슈 #20544)면 그 세션의 이름, 아니면 ''."""
    row = tracker.get(conn, primary) if primary else None
    return _session_display(conn, primary, row["title"]) if tracker.is_chat(row) else ""


def _far_name_why(bg_id):
    """이름을 못 고친 세션이 다른 PC 의 것이면(이슈 #20676) 그 까닭, 이 PC 의 것이면 빈 글."""
    pc, away = sessguard.where(bg=bg_id)
    return f". {away[1]['error']}" if away else f". 세션이 {pc} 에 있다" if pc else ""


def _name_session(bg_id, primary, chat_name):
    """붙이기·떼기 뒤의 세션 이름 — 대화면 대화 이름 그대로, 이슈면 `#번호` 접두."""
    return bool(claude_run.set_session_name(bg_id, chat_name) if chat_name else claude_run.rename_session(bg_id, primary))


def _told_by_itself(conn, bg_id, pc):
    """작업자 PC `pc` 에서 도는 세션이 거울에 오르기 전에 스스로를 붙이나(이슈 #20676). 부른 세션이 곧 그 세션이라 있는 것은 확실하고, 어디
    있는지는 `X-Watchdog-Pc` 머리만 안다. 등록된 작업자의 이름이어야 하고, 이미 다른 PC 의 것으로 알거나 그것을 못 읽거나 이 PC 에 그
    세션의 흔적(산 등록, 잡 폴더, 기록)이 있으면 아니다. DB 의 빈 글은 흔적이 아니다 — 거울이 늦으면 작업자의 세션도 그렇게 적힌다."""
    row = pcs.get(conn, pc) if pc and claude_run.BG_ID_RE.match(bg_id or "") else None
    if row is None or row["ssh"] == "local" or tracker._src_now()[2].lower() != bg_id:
        return False
    try:
        if sessguard.elsewhere(bg=bg_id) not in ("", pc):
            return False
    except sessguard.RegistryError:
        return False
    import transcript
    records = os.path.join(glob.escape(transcript.projects_root()), "*", f"{bg_id}-*.jsonl")
    return not (sessguard.alive_here(bg=bg_id) or dispatch._job_dir_exists(bg_id) or glob.glob(records))


def handle_attach_api(iid, bg_id, origin, detach, told_pc=""):
    """POST /issues/<id>/attach — 세션을 이슈에 붙이거나 뗀다(이슈 #378).

    `bin/issue-attach` 전용 평문 계약이다(헤더 토큰) — `handle_close_api` 와
    같은 모양이라 응답도 HTML 이 아니라 평문이다. 판정은 전부 `_attach_core`
    가 하고 여기선 (code, 평문) 으로 좁힌다. 화면 입구(Task 8)는 이 함수가
    아니라 core 를 불러 `renamed` 를 기계로 읽는다 — 이 2-튜플 모양에
    `console.py` 디스패치와 `bin/issue-attach` 가 매여 있어 늘리지 않는다.

    **`inherit` 는 여기서 거절한다**(이슈 #1963). 위임 처분의 신원 검사(`disposition.check`)가 발사·승계 행
    (`requirement._bound_issues`)을 묶임 증거로 읽는데, 이 입구가 `inherit` 를 받으면 아무 세션이나 한 번 붙여
    증거를 만들 수 있다. 이어달리기 승계는 이 입구가 아니라 `_attach_core` 를 함수로 부른다(`relay_inherit`)
    — 그래서 `_attach_core` 자체는 그대로 둔다.

    `told_pc` 는 부른 명령이 댄 제 PC 이름(`config.PC_HEADER`)이다 — 쓰는 자리는 `_told_by_itself` 하나다."""
    if not detach and origin == "inherit":
        return 400, "inherit 는 이어달리기 승계만 쓴다 — 손으로 붙일 때는 attach·commit (#1963)"
    res = _attach_core(iid, bg_id, origin, detach, told_pc)
    return res["code"], res["msg"]


def handle_attach_form(iid, form):
    """POST /issues/<id>/attach-form — 세션 카드의 [붙이기] 폼(이슈 #378).

    이웃 폼 핸들러와 같은 **3-튜플**(code, body, loc) 이다 — `console.py` 의
    `/issues` 분기가 마지막에 한 번 `if loc:` 로 302 를 내므로 여기서 직접
    리다이렉트하지 않는다.

    **출처는 폼이 못 정한다** — `"attach"` 로 박는다(`_attach_form` 머리말).
    `origin` 을 폼에서 받으면 `launch` 한 줄로 손 세션이 무인 정리·판정 큐에
    섞인다.

    거절(400·404·409·500)은 302 가 아니라 화면으로 낸다 — 접으면 아무것도 안
    붙은 상태가 성공처럼 보인다(`handle_next` 와 같은 계약).

    성공인데 **이름만 못 고쳤으면** `?renamed=0` 을 실어 보낸다. 평문 입구는
    그 사실을 `msg` 꼬리로 말하지만 화면 입구는 문구를 버리므로, 그대로 두면
    사람이 「붙었다」만 보고 목록의 `#N` 이 안 바뀐 이유를 영영 모른다
    (`_attach_core` 머리말이 `renamed` 를 3값으로 만든 이유). **`is False`
    여야 한다** — `None`(고칠 일 없었음)까지 걸면 있지도 않은 실패를 띄운다.
    파라미터는 `?added=` 와 같은 폭(숫자만)으로 `console.do_GET` 이 거른다."""
    res = _attach_core(iid, _f(form, "bg_id").strip().lower(), "attach", "")
    if res["code"] != 200:
        return res["code"], ui.page(
            "이슈",
            ui.alert("붙이지 못했다", res["msg"],
                     "이 이슈엔 아무것도 안 붙었다 — 그 세션이 아직 도는지 "
                     "보고 다시 골라라.")
            + _back_card(iid), active="/issues"), ""
    loc = detail_loc(iid, safe_back(_f(form, "back")))
    if res["renamed"] is False:
        loc += ("&" if "?" in loc else "?") + "renamed=0"
    return 200, "", loc


def handle_session_issues_api(bg_id):
    """GET /api/session/<id8>/issues — 그 세션이 물고 있는 이슈(주 이슈 먼저).

    `bin/issue-attach` 가 「지금 붙은 이슈」와 「전부 떼기」에 쓰는 계약이라
    `/api/issues` 와 같은 JSON 모양(`_json`)이다."""
    try:
        conn = tracker.connect()
        try:
            rows = tracker.issues_of_session(conn, bg_id)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    # `kind` 는 훅이 일반 대화를 알아보는 근거다(이슈 #20544) — 없는 옛 콘솔이면 훅은 지금대로 이슈로 본다
    out = [dict(id=r["issue_id"], title=r["title"], state=r["state"], kind=r["kind"],
                origin=r["origin"], attached_at=r["attached_at"]) for r in rows]
    return _json(200, dict(bg_id=bg_id,
                           primary=(out[0]["id"] if out else None), issues=out))


def handle_session_said_api(bg_id):
    """GET /api/session/<id8>/said — 그 세션이 받았는데 처리를 안 남긴 사람 말(이슈 #20836). 멈춤 훅(`claude-plugin/hooks/said-gate.py`)이 턴
    끝마다 부른다. `{"issue": 그 세션의 이슈, "bare": [{"mid", "head", "issue"}]}` 이고, 꺼져 있거나 일반 대화거나 이슈가 없으면 `issue` 가 null 이다.
    어느 세션이 어느 말을 맡나는 `said.unsaid` 가 정한다."""
    import said
    try:
        conn = tracker.connect()
        try:
            iid, got = said.unsaid(conn, bg_id) if defaults.get(conn, said.GATE) else (None, [])
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    return _json(200, {"issue": iid, "bare": [{"mid": a.mid, "head": said.head(a), "issue": i} for i, a in got]})


def _relay_by_ledger(conn, iids, caller, ledger):
    """원장으로 넘기기(조수, 이슈 #20111)의 허가 검사 → 거절 사유 또는 "". 조수 이슈에 묶인 세션은 `ledger`(그 이슈 번호)로만
    넘긴다 — 맥락이 차면 안내 훅이 HANDOFF.md 를 쓰는 보통 인계를 권하므로, 막지 않으면 조수가 원장 없이 넘어간다. 보통 세션이
    `ledger` 를 달아도 거절이다."""
    if not ledger:
        sec = next((i for i in iids if secretary_ledger.is_secretary(tracker.get(conn, i))), 0)
        return f"조수는 handoff-relay --ledger {sec} 으로 넘긴다" if sec else ""
    if not secretary_ledger.is_secretary(tracker.get(conn, ledger)):
        return f"#{ledger} 은 조수 이슈가 아니다 — --ledger 는 조수만 쓴다"
    if ledger not in iids:
        return f"#{ledger} 에 세션 {caller} 이 묶여 있지 않다(또는 닫힌 이슈다)"
    import secretary    # 함수 안 — secretary 가 이 모듈을 부른다(순환)
    why = secretary.ledger_stale(conn, ledger, caller)
    return f"#{ledger} {why}" if why else ""


def handle_relay_api(phase, caller, new="", ledger=""):
    """`POST /api/guard/relay` — handoff-relay 의 인계 허가·잠금(이슈 #841 spec 9.3). (code, dict).

    `bin/relay-guard` 가 부른다. 묶인 이슈는 호출자(`caller`, 인계를 부른 옛 세대의 bg id)가
    산 세션 묶음(`sessguard.BOUND_ORIGINS`)으로 묶인 끝나지 않은 이슈다 — commit 묶음은 세지
    않는다(커밋 메시지로 우연히 붙는다).

    - `permit`(새 세대 발사 앞): 호출자가 조정자 세대 — 현재 조정자(칸의 bg — 묶인 이슈와 무관하게)
      이거나, 끝나지 않은 조정 이슈에 산 세션 묶음으로 묶인 세션(칸에서 내려온 옛 세대) — 면 409
      `refused: 이슈 조정자는 coord-handover 로 넘긴다` 다 — 조정자의 인계는 세대 교체 한 길이다(spec
      9.4). 그 밖에는 묶인 이슈마다 `sessguard.clear_for_launch(caller=)` 를 부른다. 인계는
      호출자 자신만 살아 있을 때 허용한다 — 남의 산 세션이나 열린 인계 잠금이 하나라도 있으면
      409 `refused: #N <사유>` 다. 예외는 그 이슈의 닫힌 인계 잠금이 넘겨준 옛 세대가 되살아나 쉬는
      관제소 세션으로 있을 때다 — 정지를 확인하고 다시 판정한다(이슈 #1384). 거절이면 사람에게 한 번
      알리고(`sessguard.alert_relay_refused`) 답의 `alerted` 에 알렸나를 싣는다 — 거절당한 세션은 재시도
      없이 사람을 기다린다. 이어 깨우기가 아니라서 `wake` 는 기본값이다. 묶인 이슈가 없으면 그대로 통과다.
      허가하면 묶인 이슈마다 새 세대를 비운 인계 잠금을 먼저 남긴다(이슈 #20676) — 띄운 뒤의 기록이 못 닿아도 그 이슈에 셋째가 안 뜬다. 기록이
      끝내 안 오면 `sessguard.resolve_leases` 가 120초 뒤 닫는다. 옛 세대의 PC 가 끊긴 동안과 이 PC 에 못 보낸 기록이 남은 동안은 안 닫는다.
    - `lease`(발사 뒤): 묶인 이슈마다 인계 잠금(`kind="relay"`, 옛 세대 caller → 새 세대 `new`)을
      남긴다 — 옛 세대가 멎을 때까지 그 이슈의 다른 시작·깨움이 거절된다. 정지 확인과 잠금 닫기는
      `sessguard.resolve_leases`(tick.py 5분 점검·`check_start`) 몫이다.

    `permit` 의 200 답은 `issues`(묶인 이슈 — 주 이슈 먼저, `tracker.issues_of_session` 순서)와 `team`(늘 거짓 — 팀 모드는
    걷혔고 handoff-relay 가 bool 을 기다린다)도 싣는다 — handoff-relay 는 DB 를 열지 않으므로(이슈 #1159 Task 12) 이 답으로 주 이슈를 안다.

    `ledger`(permit 만, 글)는 원장으로 넘길 조수 이슈 번호다(이슈 #20111). 조정자 거절 다음, 세션을 멈출 수도 있는
    `clear_for_launch` 앞에서 원장(`_relay_by_ledger`)과 폴더(`_place`)를 잰다. 그 거절은 사람에게 알리지 않는다 — 조수가 원장을
    고치고 다시 부른다. 허가면 답에 다음 세대의 발사문(`prompt` — 자리표시까지 채운 전문)과 폴더(`cwd`), 끊을 선
    (`ctx_budget`, 토큰 — 이슈 #20692)이 더 실린다. 원장이 관제소에 있어 부르는 쪽은 둘 다
    못 짓는다. `ledger` 가 없는 허가의 답에는 그 세 칸이 없다.

    단계를 모르거나 id 가 bg 꼴(`claude_run.is_bg_id`)이 아니면 400, DB 오류는 500 이다."""
    if phase not in ("permit", "lease"):
        return 400, {"ok": False, "msg": f"bad: 모르는 단계다 — {phase[:20]!r}(permit·lease)"}
    if not claude_run.is_bg_id(caller):
        return 400, {"ok": False, "msg": f"bad: 호출자 id 가 bg 꼴이 아니다 — {caller[:40]!r}"}
    if phase == "lease" and not claude_run.is_bg_id(new):
        return 400, {"ok": False, "msg": f"bad: 새 세대 id 가 bg 꼴이 아니다 — {new[:40]!r}"}
    if ledger and not re.fullmatch(r"[1-9][0-9]{0,8}", ledger):
        return 400, {"ok": False, "msg": f"bad: 원장 이슈 번호가 아니다 — {ledger[:20]!r}"}
    ledger = int(ledger or 0)
    try:
        conn = tracker.connect()
        try:
            iids, _skipped = _relay_bound(conn, caller)
            if phase == "permit":
                # 조정자 세대는 handoff-relay 를 쓰지 않는다(이슈 #841 spec 9.4) — 조정자는 HANDOFF.md 가 없고
                # 원장이 인계문이다. 칸의 세대(묶인 조정 이슈가 없어도)와, 끝나지 않은 조정 이슈에 묶인 세대
                # 전부(칸에서 내려온 옛 세대)다. 옛 세대를 인계 잠금만 막으면, 새 세대가 일찍 죽어 잠금 정리가
                # 잠금만 닫은 뒤 살아 있는 옛 세대가 조정 이슈에 relay 잠금과 조정자 아닌 세션을 남긴다.
                why = _relay_coord(conn, iids, caller)
                if why:
                    return 409, {"ok": False, "msg": f"refused: {why}"}
                if tracker.driver_of_bg(conn, caller) == driver.API:       # 허가를 받은 relay 는 Claude 를 띄운다(이슈 #20632)
                    return 409, {"ok": False, "msg": "refused: API 구동기 세션의 다음 세션은 관제소가 띄운다 — 그 세션의 "
                                                     "상자 안에서 handoff-relay 를 부른다"}
                why = _relay_by_ledger(conn, iids, caller, ledger)
                if why:
                    return 409, {"ok": False, "msg": f"refused: {why}"}
                seen = {"issues": iids, "team": False}      # 옛 handoff-relay 가 bool 을 기다린다 — 팀 모드는 없다
                if not iids:
                    return 200, {"ok": True, "msg": "ok: 묶인 이슈 없음", **seen}
                if ledger:                                  # 아래 고리가 세션을 멈출 수 있다 — 폴더 거절은 그 앞이다
                    cwd, _pc, refused = _place(conn, ledger)
                    if refused is not None:
                        return 409, {"ok": False, "msg": f"refused: #{ledger} {refused.reason}"}
                tracker.lease_blank_drop(conn, caller)      # 앞의 허가로 못 띄웠다 — 제 잠금에 제가 막히지 않게
                try:            # 새 세대는 부른 세션의 PC 에서 뜬다(이슈 #20676)
                    there = sessguard.elsewhere(bg=caller)
                except sessguard.RegistryError as e:
                    return 409, {"ok": False, "msg": f"refused: {e}"}
                for iid in iids:
                    ok, why = sessguard.clear_for_launch(conn, iid, caller, there=there,
                                                         budget_s=sessguard.RELAY_STOP_BUDGET_S)
                    if not ok:
                        alerted = sessguard.alert_relay_refused(iid, caller, why)
                        return 409, {"ok": False, "msg": f"refused: #{iid} {why}", "alerted": alerted}
                if ledger:
                    import secretary    # 함수 안 — 순환
                    seen |= {"prompt": secretary.handover_prompt(conn, tracker.get(conn, ledger), caller),
                             "ctx_budget": defaults.ctx_tokens(secretary.CUT_PCT),
                             "cwd": os.path.expanduser(cwd)}      # 묶인 글은 `~/…` 일 수 있고 relay 는 셸을 안 지난다
                for iid in iids:            # 띄운 뒤의 기록이 못 닿아도 셋째가 안 뜬다. 기록이 오면 새 세대를 적은 것으로 바뀐다(`_relay_lock`)
                    tracker.lease_add(conn, iid, "relay", caller, "")
                return 200, {"ok": True, "msg": f"ok: 묶인 이슈 {len(iids)}건 — 인계해도 된다", **seen}
            _relay_lock(conn, iids, caller, new)
            return 200, {"ok": True, "msg": f"lease: {len(iids)}건"}
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {"ok": False, "msg": f"저장소 오류: {e}"}


def _relay_coord(conn, iids, caller):
    """조정자 세대면 handoff-relay 를 거절하는 사유, 아니면 "". `iids` 는 그 세대에 묶인 열린 이슈다."""
    slot = tracker.coord_slot(conn)
    if (slot is not None and slot["bg_id"] == caller) or any(coord.is_coord(tracker.get(conn, i)) for i in iids):
        return "이슈 조정자는 coord-handover 로 넘긴다 — handoff-relay 는 쓰지 않는다"
    return ""


def _relay_bound(conn, old):
    """옛 세대가 산 세션 묶음(`sessguard.BOUND_ORIGINS`)으로 묶인 끝나지 않은 이슈 — (번호 목록, 건너뛴 행 수).
    주 이슈가 먼저다(`tracker.issues_of_session` 순서 — 새 세대의 이름이 될 이슈가 먼저 가야 이름이 안 뒤바뀐다).
    commit 묶음(커밋 메시지로 우연히 붙음)과 끝난 이슈는 건너뛴다 — 그것까지 이으면 새 세대가 `inherit` 로 붙어 그
    이슈의 산 세션으로 세어진다. 빈 id 는 조회하지 않는다(빈 bg_id 인 옛 tmux 시절 행이 통째로 걸린다). 다른 PC 로 옮겨 간 이슈(이슈 #20676)는
    세지도 않는다 — 거기는 새 회차가 잇는다."""
    if not old:
        return [], 0
    rows = tracker.issues_of_session(conn, old)
    moved = {r["issue_id"] for r in rows if r["moved_at"]}
    rows = [r for r in rows if r["issue_id"] not in moved]
    iids = list(dict.fromkeys(r["issue_id"] for r in rows
                              if r["origin"] in sessguard.BOUND_ORIGINS and r["state"] != "done"))
    return iids, sum(1 for r in rows if r["issue_id"] not in iids)


def _relay_pc(old, new):
    """이어달리기로 뜬 새 세대의 PC(이슈 #20676). 새 세대는 옛 세대의 PC 에서 뜨므로, 막 떠서 거울에 아직 없으면 옛 세대의 것이다."""
    return sessguard.row_pc(bg=new) or ("" if sessguard.alive_here(bg=new) else sessguard.row_pc(bg=old))


def _relay_ledger(conn, old, new, bound=()):
    """원장 — 옛 세대가 관제소 소유 계보(`tracker.owned_bg_ids`)일 때만 새 세대를 `via="handoff-relay"` 로 등재한다.
    사람이 직접 띄운 세션을 관제소 정리 범위로 끌어들이지 않는다(옛 `relay.record_ledger`).

    그 계보는 7일 창이다. 조수(이슈 #20111)가 한 번 빠지면 뒤의 모든 세대가 이슈 기록을 못 받으므로
    (`sessionchat._forwardable` 이 이 원장을 본다), `bound`(묶인 이슈)에 조수 이슈가 있고 그 세대면 창과 상관없이 등재한다."""
    try:
        if old not in tracker.owned_bg_ids(conn) and not any(_secretary_generation(conn, i, old) for i in bound):
            return "관제소 소유 아님"
        return "등재" if tracker.bg_launch_add(conn, new, via="handoff-relay",
                                                pc=_relay_pc(old, new)) else "등재 거부"
    except sqlite3.Error as e:
        return f"원장 기록 실패: {e}"


def relay_inherit(conn, old, new, have=()):
    """앞 세대가 물던 관제소 이슈를 새 세대에 잇는다(이슈 #378 → #1159 Task 12 에 콘솔로) — (승계 건수, 사유).

    옛 `relay.inherit_issue` 의 계약 그대로다. 원장 등재(`_relay_ledger`)와 **따로 돈다** — 승계가 필요한 세션은
    소유 게이트 **밖**(사람이 손으로 띄워 이슈에 붙인 세션)이다. 빈 옛 id·빈 새 id 로는 조회조차 하지 않는다(빈
    bg_id 인 옛 행이 통째로 걸리거나, 옛 세대 자신이 붙는다). 묶음 거름은 허가·잠금과 같다(`_relay_bound`) — 건너뛴
    건수는 사유 끝에 붙는다. 붙이기는 `bin/issue-attach` 가 닿는 그 함수(`_attach_core`, 출처 `inherit`)다 — 기록점은
    한 곳이다(docs/sessions.md). 실패는 삼킨다(이어달리기를 막지 않는다) — 사유에 실패한 이슈 번호와 콘솔이 한 말을
    실어 사람이 로그만 보고 손으로 이을 수 있게 한다. `have` 는 앞의 부름이 이미 붙인 이슈다 — 다시 붙이지 않고 승계로 센다."""
    if not old:
        return 0, "옛 id 없음 — 승계 안 함"
    if not new:
        return 0, "새 id 없음 — 승계 안 함"
    try:
        linked, skipped = _relay_bound(conn, old)
    except sqlite3.Error as e:
        return 0, f"조회 실패: {e}"
    note = f" · 커밋 묶음·끝난 이슈 {skipped}건은 안 이음" if skipped else ""
    if not linked:
        return 0, f"앞 세션이 묶인 열린 이슈 없음{note}"
    done, failed, pc = 0, [], _relay_pc(old, new)
    for iid in linked:
        if iid in have:
            done += 1
            continue
        try:
            res = _attach_core(iid, new, "inherit", "", **({"pc": pc} if pc else {}))
        except Exception as e:                                  # noqa: BLE001 — 승계 실패가 이어달리기를 막지 않는다
            failed.append(f"#{iid}({_exc_line(e)})")
            continue
        if res["code"] == 200:
            done += 1
            continue
        said = " ".join(str(res.get("msg") or "").split())[:120]
        failed.append(f"#{iid}({said or 'code=' + str(res['code'])})")
    tail = " · 실패 " + ", ".join(failed) if failed else ""
    return done, f"{done}/{len(linked)}건 승계{tail}{note}"


def _relay_keep(conn, bound, new):
    """묶인 이슈 가운데 조수 이슈(이슈 #20111)의 새 세대 행에 띄운 조수와 같은 칸(살려 둠·알림)을 켠다 → 줄 목록(조수가 없으면
    빈 목록). 승계한 행은 발사 칸이 모두 기본값이라, 안 켜면 배치 정리가 멈추고 「세션 막힘」 알림이 안 온다. 옛 세대의 살려 둠은
    건드리지 않는다 — 다시 켜면 늦춘 정지가 거둬진다."""
    import secretary    # 함수 안 — 순환
    lines = []
    try:
        for i in bound:
            row = tracker.get(conn, i)
            if not secretary_ledger.is_secretary(row):
                continue
            kept = keep_if_secretary(conn, i, row, new)
            line = "살려 둠    " + ("켬" if kept else f"못 켬 — 까닭은 이슈 #{i} 기록에 있다")
            try:
                conn.execute("UPDATE issue_session SET notify=? WHERE issue_id=? AND bg_id=?",
                             (secretary.LAUNCH_OPTS["notify"], i, new))
                conn.commit()
            except sqlite3.Error as e:
                line += f" · 알림은 못 켰다: {_exc_line(e)}"
            lines.append(line)
    except sqlite3.Error as e:
        lines.append(f"살려 둠    못 켬 — {_exc_line(e)}")
    return lines


def _relay_left(conn, bound, old):
    """조수(이슈 #20111)의 허가 뒤에 옛 세대로 온 사람 글 → 줄 목록(없거나 조수가 아니면 빈 목록). 새 세대의 원장에 없는 글이라
    옛 세대가 넘겨야 한다. 새 세대는 이미 떴으니 못 세어도 예외를 올리지 않는다 — 뒤의 늦춘 정지까지 잃는다."""
    import secretary    # 함수 안 — 순환
    try:
        n = sum(secretary.texts_after_ledger(conn, i, old) for i in bound if secretary_ledger.is_secretary(tracker.get(conn, i)))
    except Exception as e:                                  # noqa: BLE001
        return [f"남은 글    못 셌다 — {_exc_line(e)}"]
    return [f"남은 글    {n}건 — 새 세대에 넘겨라"] if n else []


def _relay_lock(conn, iids, old, new):
    """묶인 이슈마다 인계 잠금을 남기고, 허가 때 새 세대를 비워 둔 것을 걷는다. 같은 인계의 잠금이 이미 있던 이슈는 둔다 — 같은 기록이 두 번 왔다."""
    for i in iids:
        if not any(x["old_bg"] == old and x["new_bg"] == new for x in tracker.leases_of(conn, i)):
            sessguard.open_lease(conn, i, "relay", old, new)
    tracker.lease_blank_drop(conn, old)     # 새 잠금이 선 뒤다 — 사이가 안 비게


def _relay_tell(conn, iid, old, new, gave):
    """옛 세대가 다른 PC 로 옮겨 간 이슈(`gave`)의 일도 했으면 이어받은 새 세대에 여기서는 하지 말라고 알린다(이슈 #20676). 지금 못 알리면 배치가 잇는다. 새
    세대는 이미 떴고 기록도 끝났으니 예외를 안 올린다."""
    import batch     # 지연 import — `_wake_unblocked` 와 같다
    try:
        if (gave or sessguard.has_far()) and movedrow.owe(conn, old, new, iid):
            batch.tell_heirs(conn)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[issues] 새 세대 {new} 에 옮긴 이슈를 못 알렸다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


_RELAY_ONE = threading.Lock()               # 끊긴 첫 요청이 아직 도는데 같은 기록이 다시 올 수 있다
RELAY_DELAY_MAX = 3600      # 늦춘 정지 상한(초) — relay `--delay` 는 사람이 친다


def _relay_record(conn, iid, old, new, bound, *, stop, delay, inherited=None):
    """새 세대를 기록한다. 이미 이었으면 `inherited` 에 `relay_inherit` 의 답을 준다. 원장 → 승계 → 인계 잠금 → (조수면 살려 둠, 남은 글) → 늦춘 정지 순(옛 relay
    순서 그대로). 늦춘 정지는 내장 실행기의 `stop` 일(`not_before`)이고 콘솔의 대기 일 고리가 돈다 — 새 세대가 살아
    있을 때만 멈춘다(`if_alive`). 줄 목록. 같은 `old`·`new` 로 또 불러도 행이 안 는다 — 못 닿은 기록을 다시 보내는 쪽(`relaylate`)은 앞의 것이 닿았는지
    모른다."""
    lines = [f"원장    {_relay_ledger(conn, old, new, bound)}", f"승계    {(inherited or relay_inherit(conn, old, new))[1]}"]
    try:
        _relay_lock(conn, bound, old, new)
        lines.append("잠금    " + (f"lease: {len(bound)}건" if bound else "해당 없음"))
    except sqlite3.Error as e:
        lines.append(f"잠금    잠금 기록 실패: {e}")
    lines += _relay_keep(conn, bound, new) + _relay_left(conn, bound, old)
    if stop and conn.execute("SELECT 1 FROM work WHERE kind='stop' AND state NOT IN ('failed','refused') AND json_extract(payload,'$.bg_id')=?"
                             " AND json_extract(payload,'$.if_alive')=? LIMIT 1", (old, new)).fetchone():      # 진 정지는 다시 건다 — 옛 세션이 남아 있다
        lines.append(f"정지    옛 세션 {old} 의 정지는 이미 예약했다")
    elif stop:
        try:
            wid = dispatch.schedule_stop(conn, old, issue_id=iid or None, delay=delay, if_alive=new)
            at = (_dt.datetime.now() + _dt.timedelta(seconds=delay)).strftime("%H:%M:%S")
            lines.append(f"정지    옛 세션 {old} 을 {delay}초 뒤({at}) 자동 정지(새 세션 {new} 이 살아 있을 때만 — "
                         f"관제소 일 #{wid}) — 그 전에 보고를 끝내라")
        except (LookupError, sqlite3.Error, work.Refused) as e:
            lines.append(f"정지    예약 못 함 — {_exc_line(e)}. 옛 세션은 손으로 닫아라")
    return lines


# API 구동기 세션의 이어달리기(이슈 #20643). 상자 안에는 세션을 띄울 길이 없어, `handoff-relay` 가 인계문과 커밋을 실어 한 번 부르면
# 관제소가 허가, 띄우기, 기록을 한 요청에 한다. 부르는 쪽의 시한은 120초다(중계의 `ar_routes.TABLE`).
HEIR_MAX = {"prompt": 32 * 1024, "handoff": 64 * 1024}      # 바이트. handoff 는 `relay.HANDOFF_MAX` 와 같다
HEIR_POST_MAX = 3 * sum(HEIR_MAX.values()) + 16 * 1024      # 폼 본문 — UTF-8 한 바이트가 셋(`%XX`)이 된다
_HEIRS, _HEIRS_LOCK = set(), threading.Lock()               # 지금 넘기는 중인 옛 세대


def _heir_form(form):
    """상자가 보낸 칸 → (거절 사유, 칸 사전). 브랜치와 커밋이 정말 그 세션의 것인지는 구동기가 잰다.
    이름은 받지 않는다. 화면과 배치가 이름의 머리로 세션을 가르므로(`batch-…` 는 배치 세션이다) 늘 관제소가 짓는다."""
    got = {k: (form.get(k) or [""])[0] for k in ("branch", "head", "prompt", "handoff")}
    if form.get("new_id8"):
        return "API 구동기 세션의 다음 세션은 관제소가 띄운다 — new_id8 을 받지 않는다", got
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", got["head"]):
        return "head 가 커밋 번호가 아니다", got
    if not got["branch"] or len(got["branch"]) > 200:
        return "branch 가 비었거나 너무 길다", got
    for k, most in HEIR_MAX.items():
        if not got[k].strip() or len(got[k].encode("utf-8", "replace")) > most:
            return f"{k} 이 비었거나 {most // 1024}KB 를 넘는다", got
    if not got["branch"].isprintable():
        return "branch 에 줄바꿈이나 제어 문자가 있다", got
    return "", got


def _relay_heir(conn, iid, old, form):
    """API 세션 `old` 를 새 API 세션으로 잇는다 → `handle_relay_issue_api` 의 답. 거절이면 아무것도 안 떴고 옛 세션은 그대로 산다.

    답을 못 들은 상자는 다시 부른다. 넘기는 중이면 거절하고, 옛 세션을 이어받은 세션이 이미 살아 있으면 띄우지 않고 앞의 부름이 적다
    만 기록을 마저 한 뒤 그 세션을 말한다."""
    why, got = _heir_form(form)
    if why:
        return 400, {"ok": False, "msg": f"bad: {why}"}
    with _HEIRS_LOCK:
        if old in _HEIRS:
            return 409, {"ok": False, "msg": "refused: 이미 넘기는 중이다 — 1~2분 뒤 다시 부르면 뜬 세션을 알려 준다"}
        _HEIRS.add(old)
    try:
        with driver.requiring(driver.API):
            return _heir_launch(conn, iid, old, got)
    finally:
        with _HEIRS_LOCK:
            _HEIRS.discard(old)


def _heir_was(conn, old):
    """옛 세션의 원장에 적힌 모델, 없으면 None."""
    row = conn.execute("SELECT model FROM issue_session WHERE bg_id=? AND model<>'' ORDER BY id DESC LIMIT 1", (old,)).fetchone()
    return row[0] if row else None


def _heir_model(conn, old):
    """이어받을 세션의 모델 — 적힌 모델을 구동기가 이제 안 받으면 그 기본 모델이다. 구동기는 옛 세션의 모델로 띄우고 이 값은 안 쓴다(`driver` 의
    `heir`). 이어받은 세션이 옛 세션과 같은 구동기로 가게 하는 값이다."""
    return driver.fit(driver.API, _heir_was(conn, old), None)[0]


def _heir_launch(conn, iid, old, got):
    def no(why, **more):
        return 409, {"ok": False, "msg": f"refused: {why}", **more}

    bound, _skipped = _relay_bound(conn, old)
    if not bound:
        return no("이 세션에 묶인 열린 이슈가 없다. 넘기지 말고 하던 일을 마무리하고 보고한다")
    if iid != bound[0]:
        return no(f"이 이어달리기의 주 이슈는 #{bound[0]} 다(받은 #{iid})")
    why = _relay_coord(conn, bound, old) or _relay_by_ledger(conn, bound, old, 0)
    ts = tracker.teamsync_for_issue(conn, iid)
    why = why or (ts.launch_gate(iid, conn=conn) if ts is not None else "")
    if why:
        return no(why)
    try:
        rows = {r["bg"]: r for r in sessguard.registry_rows()}
        there = sessguard.elsewhere(bg=old)
    except sessguard.RegistryError as e:
        return no(str(e))
    if old not in rows:
        return no(f"세션 {old} 이 살아 있지 않다")
    # 산 이어받은 세션은 구동기의 행이 말한다. 기록을 보면, 띄운 뒤 적기 전에 콘솔이 죽은 것을 남의 세션으로 읽어 거절하고 둘 다 남긴다
    try:
        heir = next((r for r in driver.live_rows() if r.get("heir_of") == old), None)
    except driver.DriverError as e:
        return no(str(e))
    if heir:
        lines = [f"발사    {heir['bg']} · 앞의 부름이 이미 띄웠다"]
        if heir["heir_head"] != got["head"]:        # 커밋이 같으면 브랜치 이름이 달라도 건너갈 것은 다 건너갔다
            lines.append(f"커밋    그 세션은 앞의 부름이 보낸 {heir['heir_head'][:9]} 과 그때의 인계문으로 떴다. 그 뒤의 커밋은 "
                         f"`api/{old}/{got['branch']}` 에 있다")
        return _heir_record(conn, iid, old, heir["bg"], bound, lines, again=True)
    model = lambda: _heir_model(conn, old)
    why = driver.refusal(conn, iid, model)         # 아래가 쉬는 세션을 멈출 수 있다 — 못 띄울 것이면 그 앞에서 거절한다
    if why:
        # 이 길은 상자의 커밋을 그 자리에서 건네야 해 줄에 못 선다. 기다리면 풀리는 까닭이면 줄에 서는 길을 말한다. 합격선이 없으면 그 길은 새 번호만 딴다
        if driver.paused(conn, iid, _heir_was(conn, old)) and same_issue_track(tracker.get(conn, iid)["body"]):
            why += (f'. 풀린 뒤에 다음 회차가 저절로 뜨게 하려면 커밋하고 `issue-followup {iid} "<남은 일>" --body-file HANDOFF.md` 를 부른 뒤 턴을 끝낸다. '
                    f"커밋은 원래 저장소의 `api/{old}/<브랜치>` 에 남으니 그 이름을 인계문에 적는다")
        return no(why)
    for i in bound:
        ok, why = sessguard.clear_for_launch(conn, i, old, there=there, budget_s=sessguard.RELAY_STOP_BUDGET_S)
        if not ok:
            return no(f"#{i} {why}", alerted=sessguard.alert_relay_refused(i, old, why))
    row = tracker.get(conn, iid)
    seq = f"i{iid}x{len(tracker.sessions_for(conn, iid)) + 1}"
    display = _session_display(conn, iid, row["title"])
    try:
        # 상자가 쓴 글이라 자리표시를 채우지 않는다 — 채우면 관제소의 경로가 상자로 들어가고, 모르는 이름이면 발사가 거절된다
        _name, rc, out = dispatch.run_claude(prompt_pieces.protect(got["prompt"]), seq, cwd=rows[old]["cwd"], display=display, issue_id=iid,
                                             model=model() if driver.by_model(conn) else None,
                                             perm_mode=None,        # 권한은 구동기가 옛 세션의 것을 그대로 잇는다
                                             heir=(old, got["branch"], got["head"], got["handoff"]))
    except Exception as e:  # noqa: BLE001 — 떴을 수 있다. 다시 부르면 산 이어받은 세션을 찾아 마저 적는다
        return 500, {"ok": False, "msg": f"띄우기를 확정하지 못했다 — {_exc_line(e)}"}
    new = claude_run.parse_bg_id(out) if rc == 0 else ""
    if not new:
        return no(f"다음 세션을 못 띄웠다 — {_one_line(out) or f'rc={rc}'}")
    return _heir_record(conn, iid, old, new, bound, [f"발사    {new} 「{display}」"])


def _heir_record(conn, iid, old, new, bound, lines, *, again=False):
    """뜬 `new` 를 기록한다 → `handle_relay_issue_api` 의 답. 어디서 끊겨도 다시 부르면(`again`) 남은 것만 마저 한다."""
    # 발사 원장의 구동기는 띄운 쪽이 적는다. 그 앞에서 콘솔이 죽었으면 이 줄이 없어 Claude 세션으로 읽힌다
    tracker.bg_launch_add(conn, new, via="handoff-relay", driver=driver.API)
    have = {r["issue_id"] for r in tracker.issues_of_session(conn, new)} if again else ()
    inherited = relay_inherit(conn, old, new, have)
    if not inherited[0]:                    # 이슈 없는 세션은 상자에서 아무것도 못 한다. 옛 세션까지 멈추면 일이 끊긴다
        stopped = dispatch.stop_session(new)[0]
        return 409, {"ok": False, "msg": f"refused: 새 세션 {new} 에 이슈를 못 붙여 "
                                         f"{'도로 멈췄다' if stopped else '멈추려 했지만 못 멈췄다'} — {inherited[1]}"}
    try:
        driver.pin_launch(conn, iid)
    except Exception as e:  # noqa: BLE001 — 표식 하나 때문에 잠금과 정지를 못 적으면 두 세션이 함께 돈다
        lines = [*lines, f"표식    구동기 표식을 못 달았다 — {_exc_line(e)}"]
    return 200, {"ok": True, "new_id8": new, "lines": [
        *lines, *_relay_record(conn, iid, old, new, bound, stop=True, delay=dispatch.STOP_DELAY_SEC, inherited=inherited)]}


def handle_relay_issue_api(iid, form):
    """`POST /api/issues/<N>/relay` — handoff-relay 의 이어달리기(이슈 #1159 Task 12, 열린 결정 5).
    relay 는 DB 를 열지 않는다(하위 설계 2 의 8절) — 옛 relay 가 직접 하던 원장 적기·이슈 이어받기·묶인 이슈 찾기를
    여기서 한다. `bin/relay-guard relay` 가 부른다. (code, dict) — 200 이면 `lines`(relay 가 그대로 찍는 줄)다.

    폼: `old_id8`(필수) · `old_sid`(있으면 앞 여덟 자가 `old_id8`) · `new_id8`(필수 — relay 가 띄운 새 세대) · `delay`(늦춘 정지 초) · `stop`(1 이면
    옛 세대를 늦춰 멈춘다 — relay 가 bg 세션일 때만 싣는다).

    `N` 은 옛 세대의 주 이슈다(묶인 이슈가 없으면 0) — 허가 답(`handle_relay_api` 의 `issues`)이 준 값이다. 그 사이
    묶음이 바뀌었으면 409 다(남의 이슈에 새 세대를 넣지 않는다). relay 가 이미 띄웠다(`_relay_record`). 옛 세대가 맡은 것 가운데 다른 PC 로 옮겨 간
    이슈(이슈 #20676)는 빼고 잇는다. 다 옮겨 갔으면 거절한다 — 콘솔의 문(`console._moved_refused`)은 이 라우트를 안 막는다.

    옛 세대가 API 구동기의 세션이면(발사 원장이 말한다 — 폼의 칸으로 가르지 않는다) 띄우기까지 여기서 한다(`_relay_heir`)."""
    def f(key, strip=True):
        v = (form.get(key) or [""])[0]
        return v.strip() if strip else v

    old, new, sid, raw_delay = f("old_id8").lower(), f("new_id8").lower(), f("old_sid").lower(), f("delay")
    if not claude_run.is_bg_id(old):
        return 400, {"ok": False, "msg": f"bad: 옛 세대 id 가 bg 꼴이 아니다 — {old[:40]!r}"}
    try:
        conn = tracker.connect()
        try:
            if tracker.driver_of_bg(conn, old) == driver.API:
                return _relay_heir(conn, iid, old, form)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {"ok": False, "msg": f"저장소 오류: {e}"}
    if new and not claude_run.is_bg_id(new):
        return 400, {"ok": False, "msg": f"bad: 새 세대 id 가 bg 꼴이 아니다 — {new[:40]!r}"}
    if sid and sid[:8] != old:
        return 400, {"ok": False, "msg": "bad: old_sid 의 앞 여덟 자가 old_id8 과 다르다"}
    if raw_delay and not (raw_delay.isascii() and raw_delay.isdigit() and len(raw_delay) <= 9):
        return 400, {"ok": False, "msg": f"bad: delay 는 0 이상 정수(초)다 — {raw_delay[:20]!r}"}
    # 상한은 접는다 — relay `--delay` 는 사람이 친 값이라, 거절하면 이미 뜬 새 세대의 원장·승계까지 잃는다.
    delay = min(int(raw_delay), RELAY_DELAY_MAX) if raw_delay else dispatch.STOP_DELAY_SEC
    stop = f("stop") == "1"
    if not new:
        return 400, {"ok": False, "msg": "bad: 개인 모드는 relay 가 띄운 새 세대 id(new_id8)를 싣는다"}
    try:
        conn = tracker.connect()
        try:
            bound, _skipped = _relay_bound(conn, old)
            want = bound[0] if bound else 0
            gave = movedrow.gave(old)
            if gave and not want:
                return 409, {"ok": False, "msg": f"refused: {movedrow.refusal(old)}"}
            if iid and want and iid != want:            # 기록이 늦는 사이 팀으로 올라 번호가 바뀌었거나 주 이슈가 다른 PC 로 옮겨 갔다
                import teampromote      # 함수 안 — 올린 이슈에만 쓴다
                iid = want if iid in gave or teampromote.promoted_to(conn, iid) in (want, *gave) else iid
            if iid != want:
                why = (f"이 이어달리기의 주 이슈는 #{want} 다(받은 #{iid})" if want
                       else f"옛 세대 {old} 는 묶인 열린 이슈가 없다 — 0 으로 부른다(받은 #{iid})")
                return 409, {"ok": False, "msg": f"refused: {why}"}
            ts = tracker.teamsync_for_issue(conn, iid) if iid else None
            why = ts.launch_gate(iid, conn=conn) if ts is not None else ""
            if why:
                # 담당 문턱(이슈 #2294 판 C 3.9) — 남이 담당인 팀 이슈에 이 PC 의 새 세대를 넣지 않는다.
                return 409, {"ok": False, "msg": f"refused: {why}"}
            with _RELAY_ONE:
                lines = _relay_record(conn, iid, old, new, bound, stop=stop, delay=delay)
            _relay_tell(conn, iid, old, new, gave)
            return 200, {"ok": True, "lines": lines + ([f"옮김    {', '.join(f'#{i}' for i in gave)} 는 다른 PC 로 옮겨 가 안 이었다"] if gave else [])}
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {"ok": False, "msg": f"저장소 오류: {e}"}


def handle_decisions_api(q):
    """`GET /api/decisions[?pending=1][&issue=<n>]` — 세션이 미응답 결정을
    **당겨 읽는** 유일한 길(이슈 #404).

    이 경로가 없던 동안 세션은 발사 프롬프트에 실린 로그 10건이 전부였다 —
    도중에 "지금 뭐가 열려 있나" 를 물을 수 없어, 화면 HTML 을 curl 로 긁는
    우회가 생길 자리였다(docs/components.md 가 그걸 금한다).

    `/api/issues` 와 같은 JSON 모양(`_json`)이다 — 여긴 목록이라 500 자리
    `sqlite3.Error` 를 그 이웃(`handle_api_list`)과 같은 방식으로 받는다
    (tracker.py 모듈 머리말: "호출자(issues.handle_*)가 그 예외를 잡아
    화면으로 낸다"). `issue` 값은 `parse_decision_path`·`handle_answer` 가
    이미 쓰는 `isdecimal()` 거름망을 그대로 따른다 — 감싸지 않은 `int()` 는
    4300 자리 넘는 문자열에서 ValueError 를 던지고, 그러면 400 이어야 할
    요청이 500 으로 샌다."""
    raw_iid = (q.get("issue") or [None])[0]
    iid = None
    if raw_iid:
        if not raw_iid.isdecimal():
            return _json(400, {"error": f"issue 가 숫자가 아니다: {raw_iid!r}"})
        try:
            iid = int(raw_iid)
        except ValueError:
            return _json(400, {"error": "issue 값이 너무 길다"})
    state = "open" if q.get("pending") else None
    try:
        conn = tracker.connect()
        try:
            rows = tracker.decisions(conn, iid, state=state)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _json(500, {"error": str(e)})
    out = [{"id": r["id"], "addr": f'{r["issue_id"]}.{r["seq"]}',
            "issue_id": r["issue_id"], "seq": r["seq"],
            "title": r["title"], "body": r["body"],
            "options": tracker.decision_options(r),
            "default_opt": r["default_opt"],
            "default_note": r["default_note"], "state": r["state"],
            "answer": r["answer"], "answer_opt": r["answer_opt"],   # 보기를 고르고 글도 붙인 답은 answer 가 글뿐이다(#20110)
            "answered_by": r["answered_by"],
            "created": r["created"]}        # 멈춤 훅(`ask-card.py`)이 「이번 턴에 올린 결정」을 가른다(#20153)
           for r in rows]
    return _json(200, out)
