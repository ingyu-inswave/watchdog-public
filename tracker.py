"""tracker — 개인 이슈 저장소(SQLite). 화면 무관: HTML 0, 렌더 0.

쓰는 주체가 셋이다 — 콘솔(웹)·Claude 세션(sqlite3 직접)·cron.

**WAL 이 없애는 것은 reader-writer 경합뿐이다.** writer-writer 는 그대로 남아, 다른
쓰기가 트랜잭션을 쥐고 있으면 `busy_timeout` 만큼 기다렸다가 `OperationalError:
database is locked` 로 죽는다(2026-08-11 실측). "WAL 켰으니 동시 쓰기는 됐다"로
읽으면 안 된다 — 그래서 호출자(issues.handle_*)가 그 예외를 잡아 화면으로 낸다.

`source` 부분 유니크 인덱스가 회의록 중복 등록을 막는다. 애플리케이션에서 '이미
있나' 조회 후 넣는 방식은 동시 제출에서 샌다 — 제약을 DB 에 둔다."""
import collections
import contextlib
import datetime as _dt
import functools
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse

# 머지 큐가 다루는 저장소 레지스트리(이슈 #170). 이 모듈이 화면·프로세스를 안
# 타는 원칙은 그대로다 — config 는 상수만 든 모듈이라 의존이 한 방향이다.
import askcopy  # 팀원 요청 사본 표 읽기(이슈 #20494 판 2) — 표준 라이브러리만 싣는다
import claude_run
import config
import dbdoor
import dbguard
import driver
import mineweek  # 매주 하는 일의 날짜 셈(이슈 #20152 판 3) — 표준 라이브러리만 싣는다
import onelook  # 화면 하나를 짓는 동안 한 번만 읽기(이슈 #20853) — 표준 라이브러리만 싣는다
import recheck  # 다시 챙길 날 판정(이슈 #20147) — 표준 라이브러리만 싣는다
import secretary_ledger  # 조수 판별(이슈 #20111) — 표준 라이브러리만 싣는다
import teamrange
import teamschema
import work
import wdhome

DB_PATH = os.environ.get("WATCHDOG_TRACKER_DB",
                         wdhome.path("tracker.db"))

STATES = ("open", "doing", "hold", "done")
# 팀 콘솔로 옮기는 중(이슈 #1165 A8) — 이 태그가 붙은 이슈는 발사를 거절한다(`issues._migrate_hold_line`). 붙이는 것은
# `migrate plan --mark`(전환일 1단계), 되돌리기는 태그를 떼는 것이다.
MIGRATE_HOLD_TAG = "hold:migrate"
# 결정의 단계 칸(이슈 #1024 spec 5.7) — 세션이 스스로 정한 결정(`bin/issue-decided --step`)을
# 어느 큰 단계에 놓을지. 세션 목록 `/sessions` 의 큰 단계 여섯과 같은 이름·같은 순서다.
# 빈 값('')은 「칸 없음」이고 화면은 회차 끝 「세션이 정한 것 N」에 넣는다.
STEPS = ("설계", "계획", "구현", "리뷰", "리포트", "머지")
PRIOS = ("high", "normal", "low")
STATE_LABEL = {"open": "열림", "doing": "진행", "hold": "보류", "done": "완료"}
PRIO_LABEL = {"high": "높음", "normal": "보통", "low": "낮음"}

# 'idea' = 인박스 조각(이슈 #354) — 아직 이슈가 아닌 것. 이슈 화면에는
# VIEW `issue_task` 가 가리고, 발사·승격 때 'normal' 로 올라온다.
# 'chat' = 일반 대화(이슈 #20544) — 이슈를 만들지 않고 연 대화. 같은 뷰가 가리고, 조각과 달리 세션이 붙는다.
CHAT_KIND = "chat"
# 이슈가 아닌 행 — 이슈 화면·사슬·팀 판정 어디에도 안 선다. 원표(`issue`)를 바로 읽어 `kind` 를 견주는 자리는 이 묶음을 본다.
# 「조각이냐」만 묻는 자리(인박스, 발사·붙이기 거절)는 'idea' 하나를 그대로 견준다 — 일반 대화는 띄우고 붙인다.
HIDDEN_KINDS = ("idea", CHAT_KIND)
KINDS = ("urgent", "dated", "unblock", "normal") + HIDDEN_KINDS
KIND_LABEL = {"urgent": "긴급", "dated": "기한", "unblock": "차단해제", "normal": "일반"}
# 화면 선택지(필터 칩·부류 드롭다운)용 — 'idea'·'chat' 은 KIND_LABEL 에도 없고
# 이슈 화면 선택지에도 없다(뷰가 가리는 것과 같은 이유). `KINDS` 를 그대로
# 돌며 KIND_LABEL[k] 를 찾던 자리가 KeyError 로 실측됐다(issues.py 필터
# 칩·부류 드롭다운, defaults.py 「이슈 등록 기본값」).
TASK_KINDS = tuple(k for k in KINDS if k not in HIDDEN_KINDS)
# `issue_session.origin` 의 값 도메인(이슈 #378) — 스키마 주석과 짝이다.
# 'repair'(이슈 #841)는 머지 워커가 띄운 수리 세션이다 — 관제소가 띄웠으니 가드의
# 묶음(sessguard.BOUND_ORIGINS)에는 들지만, 회차의 발사 옵션 박제가 아니다.
# 'promote'(이슈 #20080)는 팀으로 올리기가 옛 번호의 묶인 세션 행을 새 번호로 복사한 행이다 — 가드 묶음에 들고
# `last_launch_session` 이 발사분이 없을 때 읽지만, 'launch' 가 아니라 자동 정리·판정 큐·회차 수에 두 번 세지 않는다.
ORIGINS = ("launch", "attach", "commit", "inherit", "repair", "promote")
# **손 붙이기 입구(`POST /issues/<N>/attach`)가 받는 값**. `launch` 는 관제소가
# 직접 띄운 발사분 전용이라 여기서 빠진다 — 그 값이 들어오면 사람이 터미널에서
# 띄운 세션이 자동 회수(`owned_bg_ids`)·판정 큐에 섞이고 `last_launch_session`
# 으로 잡혀 그 이슈의 자동발사가 조용히 꺼진다. 게다가 되돌릴 길이 없다:
# `detach_session` 이 발사분을 안 뗀다. TASK_KINDS 와 같은 파생 관용구다.
# 'repair' 도 뺀다 — 머지 워커만 쓰는 값이라 손 붙이기가 받으면 수리 세션 흉내가
# 된다(이슈 #841). 'promote' 도 뺀다 — 팀으로 올리기만 쓰는 값이다(이슈 #20080).
ATTACH_ORIGINS = tuple(o for o in ORIGINS if o not in ("launch", "repair", "promote"))
# 이슈 출처(이슈 #619)의 닫힌 어휘 — `issue.src_kind` 의 값 도메인이고
# `decisions.ANSWER_SOURCES`·`issue_session.origin` 과 같은 꼴이다.
#   web=콘솔 화면 · cli=`bin/issue-*` · session=세션이 모듈을 직접 호출 ·
#   batch=배치 잡 · ingest=메일·메모·회의록 따오기 · child=후속·쪼개기·인계 ·
#   direct=그 밖(사람 REPL·cron·세션 밖 스크립트) ·
#   steward=관리인 라우트가 검사를 통과시킨 뒤 심는 출처(이슈 #914) ·
#   dispose=위임 처분 길이 검사를 통과시킨 뒤 심는 출처(이슈 #1963, `disposition`) —
#   담당 게이트(`OWNER_GATE_OPEN`)는 열지 않는다 ·
#   sync=팀 서버와 주고받는 쓰기(이슈 #2294 판 B 2.3) — 콘솔의 보낼 칸에서 서버로 간 쓰기와 서버에서 받아
#   사본에 넣는 쓰기다. 담당 게이트는 보내기 전 콘솔이 이미 걸렀으므로 연다. 헤더로는 못 만든다
#   tool=바깥 도구 문(`/api/tool/v1/`, 이슈 #20434 판 2)이 도구 토큰으로 넣은 이슈 — 담당 게이트는 열지 않고(담당 `claude`),
#   `asker_of` 4번 줄에서 `auto` 다. `src_detail` 은 도구 이름, `source` 는 `tooltoken.source_of` 열쇠
# **`session`·`direct` 는 HTTP 를 안 탄 경로다** — 「디버그」 #597·#598·#600 이
# 그 얼굴이었고(모듈 직접 호출), 화면이 사각으로 표시하는 것도 그 둘뿐이다.
# `batch`·`ingest` 도 모듈 직접 호출이지만 정상 경로라 표시 대상이 아니다.
SRC_KINDS = ("web", "cli", "session", "batch", "ingest", "child", "direct",
             "steward", "dispose", "sync", "tool")
SRC_LABEL = {"web": "웹", "cli": "CLI", "session": "세션", "batch": "배치",
             "ingest": "따옴", "child": "후속", "direct": "직접",
             "steward": "이슈 정리자", "dispose": "위임 처분", "sync": "동기화",
             "tool": "바깥 도구"}
# 화면이 **사각**으로 표시하는 갈래 — 바로 위 주석의 "HTTP 를 안 탄 경로" 둘.
# 목록 경고 점과 상세 배지 색이 이 튜플 하나를 읽는다(두 자리가 갈리면 목록에
# 안 뜨는 사각이 생긴다). batch·ingest 를 여기 넣지 마라 — 정상 경로다.
SRC_BLIND = ("session", "direct")
# 담당 게이트(#703 「공리 2 의 마지막 그물」)를 지나는 출처. 사람의 클릭(`web`)과,
# 실행권·정책·하루 상한을 통과한 관리인 행동(`steward`, 이슈 #914 spec 5.4), 그리고 콘솔이 이미 문턱을
# 거른 쓰기를 팀 서버와 주고받는 동기화(`sync`, 이슈 #2294 판 B 2.3)뿐이다.
# `steward` 는 `steward.act` 가 검사를 통과시킨 뒤에만 심고 `sync` 는 동기화 길이 심는다. 둘 다 헤더로는
# 못 만든다(`console.Handler._req_src` 는 `cli:` 접두만 받는다).
OWNER_GATE_OPEN = ("web", "steward", "sync")
# 결정 재개 표식(이슈 #580). "이 이슈의 열린 결정이 모두 닫히고 그 마지막 답이
# 사람 답이면 이 이슈에 세션을 한 번 띄운다" 는 뜻의 태그다. 가장 아래층에 두는
# 이유는 `update` 의 완료 전이가 이 값으로 표식을 떼야 하기 때문이다
# (`issues.WAIT_TAGS`·`batch.resume_on_decision` 이 이 상수를 읽는다).
WAIT_DECISION_TAG = "wait:decision"
# 판 밖 발사 대기 표식(이슈 #768) — 동시 상한에 걸린 판 밖 발사가 자리를
# 기다린다. `batch.resume_on_slot` 이 발사 직전에 떼고 완료 전이도 뗀다(아래
# 튜플). 결정 재개 표식과 같은 이유로 가장 아래층에 둔다 — 완료 전이가 이
# 값을 읽는다(`issues.WAIT_TAGS`·`batch.resume_on_slot` 도 이 상수를 읽는다).
WAIT_SLOT_TAG = "wait:slot"
# 계정 여유 대기 표식(이슈 #20259) — 계정 여유 브레이크에 걸린 자동 회차가 여유를
# 기다린다. `batch.resume_on_acct` 가 떼고 다시 띄우고, 완료 전이도 뗀다(아래 튜플).
WAIT_ACCT_TAG = "wait:acct"
# API 자리 대기 표식(이슈 #20731) — 살아 있는 API 세션이 상한(구동기의 `full`)이거나 서버가 쉬어(`driver.paused`) 못 뜬 회차다. 계정 여유와 같은 줄에 서고(같은 사건, 같은 재개)
# 한 이슈에는 둘 가운데 하나만 달린다. 무엇을 기다리는지 적는 글만 다르다.
WAIT_API_TAG = "wait:api"
LINE_TAGS = (WAIT_ACCT_TAG, WAIT_API_TAG)


def in_line(row):
    """계정 여유나 API 자리를 기다리는 줄에 선 이슈인가."""
    return any(t in LINE_TAGS for t in ((row["tags"] if row else "") or "").split(","))


def line_mark(conn, iid, tag, *, commit=True):
    """줄에 선 이슈의 표식을 `tag` 하나로 맞춘다."""
    add_issue_tag(conn, iid, tag, commit=False)
    for t in LINE_TAGS:
        if t != tag:
            claim_issue_tag(conn, iid, t, commit=False)
    if commit:
        conn.commit()


def press_forget(conn, iid, *, commit=True):
    """줄을 떠난 이슈의 맡긴 사건에서 사람이 고친 발사문을 비운다(이슈 #20731) — 뜰 때 한 번 쓰는 글이다."""
    conn.execute("UPDATE session_event SET detail=json_set(detail,'$.press.prompt','') WHERE issue_id=? AND kind=?"
                 " AND json_extract(CASE WHEN json_valid(detail) THEN detail END,'$.press.prompt')<>''", (iid, ACCT_WAIT_EV))
    if commit:
        conn.commit()


# 계정 여유 대기 사건 — 이슈 행 예약 읽기(`reserve.room`)가 `issues` 를 못 싣는다(이슈 #20485 3-2). `issues.ACCT_WAIT_EV` 가 다시 내보낸다.
ACCT_WAIT_EV = "acct_wait"
# 다른 PC 대기 표식과 사건(이슈 #20676) — 그 PC 에 못 전한 답이나 못 띄운 회차가 맡겨져 있다. 적고 고치는 것은 `farwait`, 다시 미는 것은
# `batch.resume_on_pc` 이고, 완료 전이도 뗀다(아래 튜플).
WAIT_PC_TAG = "wait:pc"
PC_WAIT_EV = "pc_wait"
# 판 밖 발사 표식(이슈 #768, `issue-new --now`) — 정의 자리가 tracker 인
# 이유는 이 이름을 읽는 코드가 tracker 안에도 있어서다(`merge_register` 의
# 태그 합집합이 병합 시 이 표식을 지운다, 접면 리뷰 F1b) — tracker 는
# issues 를 import 할 수 없으니(반대 방향은 된다) 상수가 issues 에만 있으면
# merge_register 가 못 읽는다. 의미·승계 규칙(재귀 금지·동시 상한·대기
# 재개가 고르는 기준, 자식이 안 물려받는 이유) 설명은 이 값을 재노출하는
# `issues.SPAWN_TAG` 쪽 주석이 SOT.
SPAWN_TAG = "판밖발사"
# 사람이 바란 일을 `issue-new --now` 로 바로 띄운 표식(이슈 #20432) — 조수에게 부탁했거나 사람 글 번호가 붙은 이슈(`asker` 가
# `auto` 가 아닌 것)다. 위 표식 대신 달아 화면에 세션이 찾아 띄운 것으로 보이지 않게 하고, 발사 옵션도 일반 기본값을 쓴다.
# 막이(동시 상한·`--now` 되풀이 금지·자리 대기 재개)는 둘이 같다 — 그 자리들은 `SPAWN_TAGS` 로 읽는다.
ASKED_TAG = "요청발사"
SPAWN_TAGS = (SPAWN_TAG, ASKED_TAG)
# 판 밖 후속 표식(이슈 #1799) — `issue-followup --outside` 로 딴 자식이 등록될 때 붙는다. 「이 이슈부터 새 트랙」이라는
# 뜻이다 — 부모 합격선 밖에 일부러 둔 일이라, 부모의 다음 판·결정 이월·완주 판정이 그 자식과 그 아래를 부모 몫으로 읽지
# 않게 한다(`track_of`). 위 `판밖발사` 와 다른 표식이다 — 쉼표로 쪼갠 토큰 전체로 비교하고 부분 문자열로 재지 마라.
# 자식은 물려받지 않는다(`issues._strip_wait`·`handle_followup`) — 판밖 이슈의 보통 후속은 그 판밖 이슈의 다음 판이다.
OUTSIDE_TAG = "판밖"
# 조정 이슈 표식(이슈 #841) — 큰 일 하나를 맡은 부모 이슈다. 이 태그가 붙은 이슈의
# 「발사」는 현재 조정자를 부르는 것이고(`coord.call`), 그 자식이 조각이다. 자식은
# 물려받지 않는다(`issues._strip_wait`·`handle_followup`) — 물려받으면 조각이 또
# 조정 이슈가 되어 발사가 조정자에게 새어 간다.
COORD_TAG = "조정"
# 자동 수리 이슈 표식(이슈 #20277) — 검사 잡·`mainfix`·수리 지시문이 빨강(CI·배치 게이트·main 시험·공개 발행·배포 되돌림)을 보고 스스로 연
# 이슈에 붙는다. 이 꼬리표가 붙은 이슈는 이슈 목록 차례·수에서 빠지고 거르기 끝 층에만 선다(`flow.tab_key` 의 `"job"`). 세션이 연 이슈
# (`asker == "auto"`, 이슈 #20259)와 다른 축이다 — 그쪽은 누가 바랐나, 이쪽은 기계의 수리 일이다.
REPAIR_TAG = "auto:repair"
# 허브 낱말(이슈 #20134 판 2) — 허브에서 생긴 이슈는 처음 쪽 이슈(`issue.from_id`)가 아니라 저마다 처음 이슈다.
# 낱말은 `fieldstart.FIELD_TAG`·`secretary_ledger.TAG`·`secretary_ledger.TEMP_TAG`·`COORD_TAG` 와 같다 — tracker 는 앞의 둘을
# import 하지 못하니(순환) 적어 두고 `tests/test_workspan_store.py` 가 같음을 잰다.
HUB_TITLE_HEAD = "[기술지원]"
HUB_TAGS = ("기술지원", "조수", "임시조수", COORD_TAG)
# 창 태그(이슈 #20259) — 허브 낱말에서 조정 이슈를 뺀 것. 사람이 말을 거는 창(기술지원·조수·임시 조수)이라 거기 붙은 세션이
# 연 이슈는 사람이 바란 일(`me`)이고, 조정 이슈에 붙은 세션(이슈 조정자)이 연 조각은 세션이 연 이슈(`auto`)다(`asker_of`).
WINDOW_TAGS = tuple(t for t in HUB_TAGS if t != COORD_TAG)
# 누가 바랐나 값(이슈 #20259) — 칸 기본값 '' 은 「채우기 전」이고 `me` 로 읽는다(`is_auto`).
ASKERS = ("me", "auto")
# 누가 바랐나를 옮긴 로그 줄(이슈 #20259) — 값이 실제로 바뀐 때만 남긴다(`set_asker`).
ASKER_LINE = {"me": "[목록 갈래] 내 목록으로", "auto": "[목록 갈래] 세션이 연 이슈로"}
ASKER_HAND_LINE = "[내 목록으로] 사람이 손으로 띄웠다"
# 손으로만 띄울 판(이슈 #1481) — 세션이 `issue-followup --no-launch` 로 「띄우지 말라」고 넘긴 이슈에 붙는다. 붙어
# 있으면 어느 자동 길(닫기 뒤 다음 판·이어달리기·인계 후속·push·머지 재개·승인 대기열)도 그 이슈를 안 띄우고
# (자동 발사 문 `launchgate` 가 막고, 대기열은 칩이 사람 차례라 고르지 않는다), 사람이 손으로 띄우면 떨어진다
# (`issues._mark_doing`). 자식은 물려받지 않는다(`issues._strip_wait`). `_auto_launch` 를 지나면서도 사람 손이 방아쇠라
# 이 표식을 안 보는 길은 둘이다 — 결정 답 재개(`by="answer"`)와 코드 코멘트 발사(`by="hand"`).
NO_LAUNCH_TAG = "hold:no-launch"
# 스스로 띄울 때의 구동기를 못 박는 표식(이슈 #20637) — `driver:api` 면 API 세션의 상자가 글을 쓴 이슈다. 사람이 안 누른 발사는 그 구동기로만
# 뜬다(`driver.pin_refusal` 을 `launchgate` 가 묻는다). 자식 판도 물려받는다 — 상자의 글이 그 판의 지시문에 든다.
DRIVER_TAG_PREFIX = "driver:"
# 위임 처분 「등록만」으로 만든 이슈의 표식(이슈 #1963, 설계 6.3) — `NO_LAUNCH_TAG` 와 함께 붙고 저녁 알림에 실린 다음
# 날 아침에 풀린다. 이름의 정본은 `disposition.HOLD_TAG` 이고 값은 여기 하나다 — `triage_chip` 이 이 글자를 보는데
# tracker 는 disposition 을 import 할 수 없다(disposition 이 tracker 를 읽는다).
DISPOSE_HOLD_TAG = "위임대기"
# 「위임대기」가 풀릴 때 띄울 이슈의 표식(이슈 #20794) — 사람이 정한 것을 「띄운다」로 뒤집으면 단다(`settleflip`). 자식은 물려받지 않는다.
DISPOSE_LAUNCH_TAG = "위임발사"
# 이슈 조정자가 스스로 승인한 조각(`disposition.approve`, 부모가 조정 이슈)의 보류 — 두 표식이 붙지만 사람이 띄울 판도 판정할 차례도
# 아니다. 「위임대기」가 풀리면 이슈 조정자가 띄운다(이슈 #20306). 「등록만」 이슈는 부모가 없어 가른다
COORD_HOLD_WORD = "보류 풀림 기다림"


COORD_HOLD_SRC = ("dispose", "자가 승인")     # 자가 승인이 심는 출처 — `disposition.SRC_KIND`·`APPROVE_KIND` 와 같은 글자


def coord_held(row):
    """스스로 승인한 조각이 보류 풀림을 기다리나 — `DISPOSE_HOLD_TAG` 가 있고 부모가 있고 출처가 자가 승인(`disposition.approve`)이다.
    부모만 보면 나중에 부모를 단 「등록만」 이슈까지 조각으로 읽혀 판정 칸을 잃는다(리뷰 지적)."""
    get = row.get if isinstance(row, dict) else (lambda k: row[k] if k in row.keys() else None)
    return (bool(get("parent_id")) and DISPOSE_HOLD_TAG in norm_tags(get("tags") or "").split(",")
            and (get("src_kind"), get("src_detail")) == COORD_HOLD_SRC)
# `update` 의 완료 전이가 떼는 재개 대기 표식 넷(이슈 #759·#768) — 결정 재개
# 표식에 push 재개(`wait:push`)·머지 재개(`wait:merge`)·판 밖 발사 대기
# (`wait:slot`) 표식을 더한다. push·머지 재개가 읽는 이름은
# `batch.WAIT_PUSH_TAG`·`batch.WAIT_MERGE_TAG` 인데, tracker 는 batch 를 import 할
# 수 없어(batch 가 tracker 를 읽는다) 값을 여기 한 번 더 적는다. 그 두 자리가
# 같은지, 그리고 사슬 승계가 벗기는 `issues.WAIT_TAGS` 에 띄우지 말라는 손 발사 표식
# (`NO_LAUNCH_TAG`, 이슈 #1481 — 대기 표식이 아니라 WAIT_TAGS 에는 없다)을 더한 것과 같은지는
# `tests/test_done_strips_wait_tags.py` 가 잰다. 이 튜플을 읽는 자리는 둘이다 — 완료 전이가 떼는 목록이고,
# 세션 목록이 `sessionlist.WAIT_TAGS` 로 받아 세션 판정의 기계 대기(`machine`)로도 읽는다. 그래서
# `hold:no-launch` 판의 끝난 회차는 다음 회차 후보(`sessionlist.NEXT_ROUND`)에서 빠진다(이슈 #1487 결정 30 ③).
WAIT_TAGS_DROPPED_ON_DONE = (WAIT_DECISION_TAG, "wait:push", "wait:merge",
                             WAIT_SLOT_TAG, *LINE_TAGS, WAIT_PC_TAG, NO_LAUNCH_TAG)
# 열린 결정에 종착지를 준다(이슈 #659). 「아무것도 안 함」이 선택지에 없어
# 기본값을 번호로 못 적은 결정이 네 배치 레인 모두에서 빠졌다 — 그 자리를
# 스키마를 바꾸지 않고 메운다. 접두로 계열을 가르는 이유: 일회성 마이그레이션이
# 원래 `default_note` 를 라벨에 병기해 「현 상태 유지 — 셋 다 …」 같은 변형을
# 만드는데, 그것도 같은 계열로 봐야 이월이 두 번 붙이지 않는다.
STATUS_QUO_PREFIX = "현 상태 유지"
STATUS_QUO_LABEL = f"{STATUS_QUO_PREFIX} — 아무것도 안 함"
# 설계·머지 승인 카드(이슈 #20611, `decisions.APPROVE_CARDS`)의 둘째 보기 — 이 글이 둘째면 보기가 둘로 정해진 카드라 「현 상태 유지」가
# 없다. 글로 가르는 까닭은 팀 서버도 `add_decision` 으로 결정을 만들고, 그쪽은 승인 표를 모르기 때문이다.
APPROVE_FIX_LABEL = "고칠 곳을 적는다 — 적은 대로 고친 뒤 다시 묻는다. 그때까지 아무것도 합치지 않는다"
# 띄우기 승인 카드(이슈 #20693)의 둘째 보기 — 뜻이 같은 자리지만 합칠 것이 아니라 띄울 것을 말한다.
APPROVE_FIX_LAUNCH = "고칠 곳을 적는다 — 적은 대로 고친 뒤 다시 묻는다. 그때까지 세션이 띄우지 않는다"
# 녹음 지우기 승인 카드(이슈 #20838)의 둘째 보기.
APPROVE_FIX_THOUGHTS = "고칠 곳을 적는다 — 적은 대로 고친 뒤 다시 묻는다. 그때까지 아무것도 지우지 않는다"
# 비밀값 카드(이슈 #20726, `secretask`)의 보기 둘. 첫 보기 글이 곧 그 카드의 표시다 — 청하지 않은 관제소와 팀 서버는 표
# `secret_ask` 에 줄이 없어도 이 글을 보고 글 답을 거절한다. 답 글의 머리는 `SECRET_IN`·`SECRET_OUT` 둘뿐이다.
SECRET_PUT_LABEL = "값을 넣는다 — 값 넣는 화면에서만 받는다. 세션은 값을 못 보고 명령에만 쓴다"
SECRET_NO_LABEL = "안 넣는다 — 세션이 값 없이 할 길을 찾거나 멈춘다"
SECRET_IN, SECRET_OUT = "값이 들어왔다", "안 넣는다"
# 확인자 카드(이슈 #20731, `proofask`)의 보기 둘 — 상자(API 세션)가 청한 독립 확인을 사람이 발사문을 읽고 띄운다. 비밀값 카드처럼 첫 보기 글이
# 표시이고 답은 제 화면에서만 받는다.
PROOF_GO_LABEL = "확인자 띄우기 — 발사문에 적힌 명령이 상자 밖에서 돈다"
PROOF_NO_LABEL = "안 띄운다 — 리포트에 「독립 확인 없음」으로 남는다"
PROOF_IN, PROOF_OUT = "확인자를 띄웠다", "안 띄운다"
SIZES = ("S", "M", "L")
SIZE_LABEL = {"S": "반나절", "M": "하루", "L": "이틀+"}
STALE_DAYS = 28

# 처리 주체(이슈 #200). '' = 미정 · 'me' = 직접 · 'claude' = 위임 큐 대상.
OWNERS = ("", "me", "claude")
OWNER_LABEL = {"": "미정", "me": "직접", "claude": "클로드"}

# 담당 **제안**(`owner_hint`)의 허용값 — `OWNERS`(확정 `owner` 의 허용값)와
# 일부러 다른 목록이다(이슈 #710). 'drop'(안 함)은 제안으로만 존재한다:
# `owner` 컬럼에 들어가면 `claude_queue`·`OWNER_LABEL`·위임 화면이 전부
# 모르는 값을 만나고, 무엇보다 "안 함"은 담당이 아니라 **종료 유형**이라
# 확정은 닫는 쪽이 `state='done'`+`end_kind='절단'` 으로 쓴다.
# 그래서 OWNERS 에 'drop' 을 더하는 대신 목록을 둘로 나눈다 — 합치면
# `update()`·`create()` 의 owner 검증이 그대로 열려 `bin/issue set --owner
# drop` 이 통과한다.
HINTS = ("me", "claude", "drop")
HINT_LABEL = {"me": "내가", "claude": "클로드", "drop": "안 함"}


def owner_labels(conn=None):
    """화면의 담당 값 글 — Claude 를 안 쓰는 관제소(`driver.on` 이 api)는 「클로드」 대신 「세션」."""
    if driver.uses_claude(conn):
        return OWNER_LABEL
    return {**OWNER_LABEL, "claude": "세션"}


def hint_labels(conn=None):
    """화면의 분류 제안 글 — Claude 를 안 쓰는 관제소는 「클로드」 대신 「세션」."""
    if driver.uses_claude(conn):
        return HINT_LABEL
    return {**HINT_LABEL, "claude": "세션"}

# 보관 기본 기간(일, 이슈 #712) — 화면이 한 번 눌러 고르는 값이다.
# **30 을 다른 자리에 박지 마라**: 기본값이 두 곳에 살면 화면이 말하는 날짜와
# 저장되는 날짜가 갈린다. 기간 자체에 상한은 없다(사람이 직접 고른 날짜는
# 그대로 받는다) — 이 값은 기본 제안일 뿐이다.
ARCHIVE_DEFAULT_DAYS = 30

# 전달 채널(이슈 #240 C1) — 편집 폼 select 와 /settings 의 `issue.channel` 이 같은
# 목록을 본다. create/update 는 **검증하지 않는다**: 기존 행·CLI(`bin/issue`)가
# 목록 밖 문자열을 이미 쓰고 있어, 허용 목록을 저장 게이트로 올리면 그 행들의
# 편집이 조용히 막힌다. '' = 미지정.
CHANNELS = ("", "회의", "메일", "메신저", "구두", "전화", "문서", "기타")
CHANNEL_LABEL = {"": "미지정"}

# UPDATE 에서 조립해도 되는 컬럼 — SQL 조립에 쓰이므로 여기 밖의 이름은 절대 안 넣는다.
# owner_hint 는 절대 넣지 않는다 — 호출자가 `update(conn, iid, owner_hint=…)` 로
# 임의로 제안을 박는 길을 막는다(공개 표면 얘기다). 실제로 그 컬럼에 쓰는 자리는
# 코드 안에 셋뿐이다: `set_owner_hint`(세션이 CLI `bin/issue-owner-hint` 로
# **제안**만 남기는 경로 — 이 함수 자신의 UPDATE 문) · `create` 의 INSERT(owner
# 게이트, 이슈 #703) · 이 `update` 함수 자신이 `_EDITABLE` 루프 뒤 sets/vals 에
# 직접 얹는 자리(owner 확정 시 제안 지우기 · owner 게이트로 제안 세우기). **사람이
# [위임 확정]을 누르는 경로(`handle_owner`)는 owner_hint 를 안 쓴다** — 그냥
# `update(iid, owner=…)` 를 부르고, owner_hint 를 지우는 쪽은 이 함수가 한다.
_EDITABLE = ("title", "body", "state", "prio", "tags", "due", "today_on",
             "kind", "requester", "channel", "promised", "size", "sessions",
             "owner", "maint", "support_url", "end_kind",
             "launch_model", "launch_effort", "launch_mode", "assignee")
# `update(expect=…)` 가 조건으로 받는 칸(이슈 #914 최종 리뷰) — 선점·사람 판정 보호가 보는
# 둘뿐이다. 이 순서대로 WHERE 에 붙고, 열 이름은 이 상수에서만 온다.
_EXPECT_KEYS = ("owner", "state")

# 유지보수 바로가기(이슈 #189 5항) 저장 게이트 — href 가 되는 값은 스킴까지
# 입력에서 받으면 javascript: 가 링크로 산다(issue_commit.gh_repo 의 교훈).
SUPPORT_URL_RE = re.compile(r"^https?://\S+$")

# 프로젝트(이슈 #26) — 브리프가 프로젝트 맥락의 정본(SOT)이다. 세션은 바로
# 반영하고 사람은 판본(project_rev)으로 diff 확인·되돌리기 한다.
# `moved` 는 `migrate seal` 만 단다(이슈 #1165 A10, spec 4.2 「같은 키로 「팀 콘솔로 옮김」 상태를 남긴다」) — 목록은
# `done` 과 같이 끝난 쪽(`PROJECT_CLOSED`)에 둔다. 편집 폼은 그 상태인 프로젝트에서만 이 값을 보인다.
PROJECT_STATES = ("active", "paused", "done", "moved")
PROJECT_STATE_LABEL = {"active": "진행", "paused": "쉬는 중", "done": "종결", "moved": "팀 콘솔로 옮김"}
PROJECT_CLOSED = ("done", "moved")
# 브리프는 「현재 상태/최근 결정/다음 할 일」만 담는 짧은 본문 — 발사 프롬프트에
# 전문이 실리므로 길면 매 세션의 프롬프트가 무거워진다. 상한 초과는 저장 거부.
MAX_BRIEF_CHARS = 4000
PROJECT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{1,31}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS issue (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  title      TEXT NOT NULL,
  body       TEXT NOT NULL DEFAULT '',
  state      TEXT NOT NULL DEFAULT 'open',
  prio       TEXT NOT NULL DEFAULT 'normal',
  tags       TEXT NOT NULL DEFAULT '',
  due        TEXT,
  today_on   TEXT,
  source     TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '',
  created    TEXT NOT NULL,
  updated    TEXT NOT NULL,
  done_at    TEXT,
  kind       TEXT NOT NULL DEFAULT 'normal',
  requester  TEXT NOT NULL DEFAULT '',
  channel    TEXT NOT NULL DEFAULT '',
  promised   TEXT,
  size       TEXT,
  rank       INTEGER,
  parent_id  INTEGER,
  started_at TEXT,
  sched      TEXT NOT NULL DEFAULT '',
  plan_days  REAL,
  pinned     INTEGER NOT NULL DEFAULT 0,
  sessions   INTEGER,
  owner      TEXT NOT NULL DEFAULT '',
  owner_hint TEXT NOT NULL DEFAULT '',
  end_kind   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_issue_state ON issue(state);
CREATE INDEX IF NOT EXISTS idx_issue_due   ON issue(due);
CREATE UNIQUE INDEX IF NOT EXISTS idx_issue_source
  ON issue(source) WHERE source <> '';
CREATE TABLE IF NOT EXISTS issue_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, at TEXT NOT NULL, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_log_issue ON issue_log(issue_id);
-- 결정 개체(이슈 #404). `[결정 필요]` 로그는 그대로 남고 구조가 옆에 선다 —
-- 로그 표를 손대면 세션 프롬프트 주입(issues._logs_block)이 함께 흔들린다.
-- seq 는 이슈 안 안정 번호다. **재사용하지 않는다** — 주소 "404.2" 가 알림
-- 딥링크와 CLI 인자로 나가므로, 번호를 되쓰면 옛 알림이 다른 질문을 연다.
CREATE TABLE IF NOT EXISTS issue_decision (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  log_id   INTEGER,
  seq      INTEGER NOT NULL,
  title    TEXT NOT NULL,
  body     TEXT NOT NULL DEFAULT '',
  options  TEXT NOT NULL DEFAULT '[]',
  default_opt  INTEGER,
  default_note TEXT NOT NULL DEFAULT '',
  state    TEXT NOT NULL DEFAULT 'open',
  answer     TEXT NOT NULL DEFAULT '',
  answer_opt INTEGER,
  answered_at TEXT,
  answered_by TEXT,
  notified_at TEXT,
  created  TEXT NOT NULL,
  carried_from INTEGER,
  carried_to   INTEGER);
CREATE INDEX IF NOT EXISTS idx_decision_state ON issue_decision(state);
CREATE UNIQUE INDEX IF NOT EXISTS idx_decision_log
  ON issue_decision(log_id) WHERE log_id IS NOT NULL;
-- idx_decision_addr(issue_id, seq 유니크)가 예전 idx_decision_issue(같은
-- 칸·같은 순서, 평범한 인덱스)를 완전히 포함해 그 평범한 인덱스는 걷어냈다
-- (2026-09-08 R4 가 유니크 인덱스만 추가하라 지시하고 기존 걷어내기를 안
-- 말해 남았던 부산물, 최종 리뷰 zero-cost).
CREATE UNIQUE INDEX IF NOT EXISTS idx_decision_addr
  ON issue_decision(issue_id, seq);
-- 발사한 세션. `tmux` 는 이름의 유래일 뿐 지금은 **표시용 라벨**이다 —
-- 2026-08-14 tmux → `claude --bg` 전환(이슈 #25) 후 실행 키는 `bg_id`
-- (claude 가 발급하는 8자 id, 세션 uuid 앞 8자)다. 옛 행은 bg_id 가 비어
-- 있고, 그 세션들은 이미 죽은 tmux 라 조작 대상이 아니다.
-- auto_next·ctx_max·model·effort·skip_perms 는 발사 시점 옵션의 박제다(이슈
-- #30·#45 추가요건). 후속 이슈 자동 이어발사(handle_handoff_api)가 "부모의 가장
-- 최근 발사 옵션"을 여기서 읽어 사슬을 타고 내려보낸다 — 세션 프롬프트에만
-- 적으면 서버가 모른다. **auto_next 는 이제 아무도 게이트로 읽지 않는다**(이슈
-- #1481 — 세션이 넘기면 이 값과 상관없이 뜬다). 칸은 남겨 두고 값은 승계만 된다. effort '지정 안 함'은 '' 하나다 — 폼의 '-' 는
-- add_session 이 '' 로 접는다(sentinel 이 둘이면 읽는 쪽마다 정규화가 는다).
CREATE TABLE IF NOT EXISTS issue_session (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, tmux TEXT NOT NULL,
  claude_sid TEXT NOT NULL DEFAULT '', created TEXT NOT NULL,
  bg_id TEXT NOT NULL DEFAULT '',
  auto_next INTEGER NOT NULL DEFAULT 0,
  ctx_max INTEGER NOT NULL DEFAULT 70,
  model TEXT NOT NULL DEFAULT '',
  effort TEXT NOT NULL DEFAULT '',
  skip_perms INTEGER NOT NULL DEFAULT 0,
  perm_mode TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_sess_issue ON issue_session(issue_id);
-- 붙인 (이슈, 세션) 쌍의 유일성은 `_migrate` 가 건다 — 조건에 쓰는 두 칸
-- (bg_id·origin)이 ALTER 로 붙는 칸이라 여기(표 생성 전)서는 못 만든다.
-- 관제소가 띄운 백그라운드 세션의 id 원장(2026-08-24). **15분 자동 정리의 범위가
-- 이 표다** — 여기 없는 세션은 사람이 터미널에서 직접 띄운 것으로 보고 마친 뒤
-- 하루 조용할 때만 멈춘다(이슈 #20055). 기록 지점을 `dispatch.run_claude` 한 곳으로 둔 이유는
-- 발사 경로가 여럿이고(배치·이슈·콘솔 /claude-run·머지 리페어)
-- 앞으로 더 생길 수 있는데, 경로마다 기록을 심으면 **빠뜨린 경로의 세션이
-- 영구히 안 닫히고 그 증상이 눈에 안 띈다**(독립 리뷰 2차 Critical).
CREATE TABLE IF NOT EXISTS bg_launch (
  bg_id TEXT PRIMARY KEY, at TEXT NOT NULL, via TEXT NOT NULL DEFAULT '',
  driver TEXT NOT NULL DEFAULT '',    -- 띄운 구동기(이슈 #20632), ''=Claude. 세션 행이 이 값을 베낀다
  pc TEXT NOT NULL DEFAULT '');       -- 세션이 사는 PC(이슈 #20676), ''=관제소 PC
-- 세션 예약 발사(이슈 #142 2항) — "지정 시각에 처리를 시작". 발사 옵션은
-- issue_session 과 같은 박제 축이고, prompt 는 **빈 값이 기본**이다(발사 시점에
-- session_prompt 로 재생성 — 예약과 발사 사이에 본문·결정 로그가 바뀌면 낡은
-- 프롬프트가 낡은 지시를 나른다). 예약 시점에 사람이 프롬프트를 직접 고친
-- 경우만 그 본문을 담는다. 행은 지우지 않는다 — fired_at/canceled_at 이 감사
-- 이력이다(batch_run 과 같은 논거). result 는 발사 결과 한 줄(launched·
-- launch-blocked·…)이고, 발사 직전 CAS 로 '발사 중'을 먼저 박아 tick 이
-- 겹쳐도 같은 예약이 두 번 뜨지 않는다(batch W7 과 같은 방향 — 놓친 발사는
-- 화면에 보이지만 중복 세션은 조용히 쌓인다).
CREATE TABLE IF NOT EXISTS launch_sched (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  at TEXT NOT NULL,
  prompt TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT 'opus',
  effort TEXT NOT NULL DEFAULT '-',
  ctx_max INTEGER NOT NULL DEFAULT 70,
  auto_next INTEGER NOT NULL DEFAULT 0,
  skip_perms INTEGER NOT NULL DEFAULT 0,
  perm_mode TEXT NOT NULL DEFAULT '',
  notify INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL,
  fired_at TEXT,
  result TEXT NOT NULL DEFAULT '',
  canceled_at TEXT,
  pc TEXT NOT NULL DEFAULT '');       -- 띄울 PC(이슈 #20676), ''=관제소 PC
CREATE INDEX IF NOT EXISTS idx_lsched_issue ON launch_sched(issue_id);
-- 방향의 승인(이슈 #20611). `launch_ask` 는 승인을 묻는 결정 카드(did = 결정 번호)가 무엇을 묻나, `launch_ok` 는 사람이 승인한
-- 기록이다. 머지 막이는 `launch_ok` 만 읽는다. kind 는 방법 승인과 머지 승인을 가르고, tip 은 승인할 때 본 브랜치 끝이다.
-- 띄우기 승인(kind `launch`, 이슈 #20693)은 `launch_ask.branch` 에 띄울 번호를 쉼표로 적고, `launch_ok` 는 번호마다 한 행이다
-- (`issue_id` 가 띄울 이슈). 띄우면 그 행을 지운다.
-- 녹음 지우기 승인(kind `thoughts`, 이슈 #20838)은 두 표의 `branch` 에 녹음 id 전부를 쉼표로 적는다. 지우면 `launch_ok` 의 행을 지운다.
CREATE TABLE IF NOT EXISTS launch_ask (
  did INTEGER PRIMARY KEY, issue_id INTEGER, kind TEXT, repo TEXT, branch TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS launch_ok (
  id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER, kind TEXT, repo TEXT, branch TEXT, did INTEGER,
  tip TEXT, at TEXT);
-- 비밀값 카드(이슈 #20726) — 결정 did 가 어느 이름의 값을 청하나. 값은 여기 없고 `secretstore` 의 `slot` 자리에 있다. 팀 서버로
-- 보내지 않는다 — 값이 이 관제소에만 있어서다.
CREATE TABLE IF NOT EXISTS secret_ask (
  did INTEGER PRIMARY KEY, issue_id INTEGER, name TEXT, slot TEXT, at TEXT);
-- 묻지 않고 정하기(이슈 #20794, `settle`) — 종류를 단 물음마다 한 줄(묶음은 물음마다). q 는 묶음 속 물음 번호(보통 결정은 0),
-- kind 는 종류(빈 것은 비율에 안 든다), mode 는 `settled`(묻지 않고 정했다)나 `asked`(물었다). rec·pick 은 1부터 세는 보기 번호이고
-- pick=0 은 글 답이다. seen_at 은 사람이 본 시각, flip_did 는 뒤집은 결정, made_issue 는 그 결정으로 만든 이슈다. 팀 서버로 보내지 않는다.
-- flip_state 는 그 뒤집기를 전한 결과다 — `going`(전하는 중)·`failed` 면 다시 누를 때 전하기만 다시 한다(`settleflip`).
CREATE TABLE IF NOT EXISTS settled (
  did INTEGER NOT NULL, q INTEGER NOT NULL DEFAULT 0, issue_id INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT '', rec INTEGER NOT NULL, mode TEXT NOT NULL, pick INTEGER,
  seen_at TEXT NOT NULL DEFAULT '', flip_did INTEGER, flip_state TEXT NOT NULL DEFAULT '', made_issue INTEGER, at TEXT NOT NULL,
  PRIMARY KEY (did, q));
CREATE INDEX IF NOT EXISTS idx_settled_flip ON settled(flip_did) WHERE flip_did IS NOT NULL;
-- 사람 말의 처리(이슈 #20836, `said`) — 말 하나에 다르게 한 부탁마다 한 줄. mid 는 대화 번호(`c…`·`dec-<결정 번호>`)이고 원문은 여기
-- 베끼지 않는다. act 는 `said.ACTS`, what 은 무엇을, line 은 어떻게 했나 한 줄, why 는 까닭, to_issue 는 맡은 이슈, did 는 다르게 한 것을
-- 남긴 결정, kept 는 그 뒤에 말한 대로 했으면 그 한 줄, sid 는 남긴 세션이다. 팀 서버로 보내지 않는다.
CREATE TABLE IF NOT EXISTS said_mark (
  id INTEGER PRIMARY KEY AUTOINCREMENT, mid TEXT NOT NULL, issue_id INTEGER NOT NULL, act TEXT NOT NULL,
  what TEXT NOT NULL DEFAULT '', line TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', to_issue INTEGER,
  did INTEGER, kept TEXT NOT NULL DEFAULT '', sid TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
  UNIQUE(mid, issue_id, what));
CREATE INDEX IF NOT EXISTS idx_said_issue ON said_mark(issue_id);
-- 내 글의 답을 본 것(이슈 #20883, `talkpair`) — 글 하나에 사람마다 한 줄. person 은 사람 번호(개인 콘솔은 0), key 는 본 때의 「상태:답의 data-k」라 답이
-- 새로 오거나 바뀌면 다시 안 본 것이 된다. mid 가 빈 줄 하나는 기준선이다 — key 가 이 표가 처음 선 때의 마지막 글 id 이고, 거기까지는 본 것으로 친다
-- (`_migrate` 가 한 번 심는다). 팀 서버로 보내지 않는다.
CREATE TABLE IF NOT EXISTS pair_seen (
  mid TEXT NOT NULL, person INTEGER NOT NULL DEFAULT 0, key TEXT NOT NULL, issue_id INTEGER NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (mid, person));
CREATE INDEX IF NOT EXISTS idx_pair_seen_issue ON pair_seen(issue_id);
CREATE TABLE IF NOT EXISTS issue_report (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, title TEXT NOT NULL,
  bytes INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL,
  verdict TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_report_issue ON issue_report(issue_id);
-- 매주 하는 일의 반복 줄(이슈 #20152 판 3, 계획이 정한 것 1~3) — 이슈 하나에 한 줄. 「이번 차례」는 늘 이슈의 `due` 이고
-- 이 표는 요일 글자(`days`, 월~일 차례 — `mineweek.valid`), 초안 작업 키(`job`), 마지막으로 끝내거나 건너뛴 차례(`done`),
-- 이번 차례로 띄운 표식(`draft_due`·`draft_at`)만 든다. 개인 이슈만 쓴다 — 이슈 칸으로 두지 않은 것도,
-- `teamsync.PURGE_ISSUE_TABLES` 에 넣지 않는 것도 이 표가 팀 서버로 가지 않기 때문이다. 작업 하나는 이슈 하나다
-- (`idx_repeat_job`, 빈 키는 여럿). 이슈를 닫아도 줄은 남는다(다시 열면 잇는다) — 지우기(`delete`)만 줄을 지운다.
CREATE TABLE IF NOT EXISTS issue_repeat (
  issue_id  INTEGER PRIMARY KEY,
  days      TEXT NOT NULL,
  job       TEXT NOT NULL DEFAULT '',
  done      TEXT NOT NULL DEFAULT '',
  draft_due TEXT NOT NULL DEFAULT '',
  draft_at  TEXT NOT NULL DEFAULT '',
  updated   TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_repeat_job ON issue_repeat(job) WHERE job <> '';
-- 사람에게 남은 할 일(이슈 #1478) — 리포트 「당신이 할 일」(--next) 한 줄이 한 행이다. 리포트를 올릴 때
-- issue_report.save 가 넣고 사람이 「했다」를 누르면 done_at 이 찬다. 이슈를 닫거나 지워도, 리포트를
-- 지워도 행은 남긴다 — 이슈가 닫혀도 사람 몫은 남아 있다는 것이 이 표를 둔 이유다(FK CASCADE 없음).
CREATE TABLE IF NOT EXISTS human_todo (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, report_id INTEGER NOT NULL,
  label TEXT NOT NULL DEFAULT '', text TEXT NOT NULL,
  created TEXT NOT NULL, done_at TEXT, done_by INTEGER);
CREATE INDEX IF NOT EXISTS idx_human_todo_done ON human_todo(done_at);
-- 첨부 파일 메타(이슈 #70 4항) — issue_report 와 같은 두 겹 구조: 메타는 DB,
-- 본문은 파일(issue_file 모듈, FILES_DIR/<issue>/<fid>). name 은 원본 파일명의
-- 정본(저장 파일명은 fid 뿐이라 여기 없으면 이름을 복원할 길이 없다).
CREATE TABLE IF NOT EXISTS issue_file (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, name TEXT NOT NULL,
  bytes INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_file_issue ON issue_file(issue_id);
-- 요약설명(이슈 #552) — sonnet 이 이슈의 전 기록을 읽고 쓴 복기용 요약의 이력.
-- 다시 요약하면 새 행이 선다(지우지 않는다). state 는 running|done|error 이고
-- basis 는 요약이 본 내용의 지문(JSON)이라 낡음 판정의 기준이다. running 행은
-- 콘솔이 재시작하면 스레드와 함께 죽어 묶이는데, 그 판정은 시각으로 한다
-- (summary_start 의 cutoff). 이슈를 지워도 남긴다 — issue_log 와 같은 운명이다.
CREATE TABLE IF NOT EXISTS issue_summary (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  state TEXT NOT NULL,
  model TEXT NOT NULL,
  started TEXT NOT NULL, finished TEXT,
  body TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
  basis TEXT NOT NULL DEFAULT '{}',
  cost_usd REAL, duration_ms INTEGER);
CREATE INDEX IF NOT EXISTS idx_summary_issue ON issue_summary(issue_id);
-- 프로젝트 첨부(이슈 #240 1항) — issue_file 의 project_id 축 미러. 본문은
-- project_file 모듈(별도 FILES_DIR/<project>/<fid> — 이슈 첨부와 루트를
-- 나눈다: 같은 루트면 <int> 폴더가 이슈·프로젝트 id 로 충돌한다).
CREATE TABLE IF NOT EXISTS project_file (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL, name TEXT NOT NULL,
  bytes INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_pfile_project ON project_file(project_id);
-- 병합(이슈 #70 3항) — N 이슈 → 1 이슈. 롤백을 위해 원본의 이전 상태를
-- 박제한다. 계보(parent_id)는 일부러 안 건드린다: 원본이 이미 다른 사슬의
-- 구성원일 수 있고, 병합은 후속(잔여 인계)이 아니라 재편이다.
CREATE TABLE IF NOT EXISTS issue_merge (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  new_issue_id INTEGER NOT NULL,
  at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_merge_new ON issue_merge(new_issue_id);
CREATE TABLE IF NOT EXISTS issue_merge_src (
  merge_id INTEGER NOT NULL, issue_id INTEGER NOT NULL,
  prev_state TEXT NOT NULL,
  resv_at TEXT NOT NULL DEFAULT '', resv_cond TEXT NOT NULL DEFAULT '', resv_woke TEXT NOT NULL DEFAULT '',
  dropped_tags TEXT NOT NULL DEFAULT '',
  wait_until TEXT NOT NULL DEFAULT '', wait_since TEXT NOT NULL DEFAULT '', wait_note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (merge_id, issue_id));
CREATE TABLE IF NOT EXISTS project (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  key     TEXT NOT NULL UNIQUE,
  name    TEXT NOT NULL,
  state   TEXT NOT NULL DEFAULT 'active',
  brief   TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL);
-- 고객 이름표와 사람이 고친 연결(이슈 #20789, `customer.py`). 이 관제소에만 있고 팀 서버로 안 보낸다. `norm` 은 비교꼴(NFKC·소문자·
-- 빈칸 없음)이라 두 고객이 같은 이름을 못 갖는다. `customer_fix.customer_id` 0 은 「고객 아님」이고 `was` 는 그때 빠진 고객이다.
CREATE TABLE IF NOT EXISTS customer (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  name    TEXT NOT NULL,
  created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customer_name (
  norm TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customer_fix (
  kind TEXT NOT NULL, key TEXT NOT NULL, customer_id INTEGER NOT NULL,
  was INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
  PRIMARY KEY (kind, key));
-- 고객 화면의 메일(이슈 #20796) — 고객마다 마지막으로 받은 줄. `names`·`days` 는 받을 때 쓴 이름들과 날 수다. 이름이 바뀌거나 날 수가
-- 늘면 줄은 남겨 읽을 때 다시 가리고, `at`·`since` 는 말하지 않는다. `since` 는 상한에 닿았을 때 가장 오래된 줄의 날짜(아니면 빈
-- 글). `customer_mail_quiet` 는 답을 안 기다려도 된다고 한 대화다. 팀 서버로 안 간다.
CREATE TABLE IF NOT EXISTS customer_mail (
  customer_id INTEGER PRIMARY KEY, rows TEXT NOT NULL DEFAULT '[]', names TEXT NOT NULL DEFAULT '',
  days INTEGER NOT NULL DEFAULT 0, since TEXT NOT NULL DEFAULT '', at TEXT NOT NULL DEFAULT '', err TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS customer_mail_quiet (
  thread TEXT PRIMARY KEY, last_at TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS project_rev (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  brief TEXT NOT NULL,
  note  TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_rev_project ON project_rev(project_id);
CREATE TABLE IF NOT EXISTS project_milestone (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  label TEXT NOT NULL,
  start TEXT,
  due   TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ms_project ON project_milestone(project_id);
CREATE TABLE IF NOT EXISTS project_person (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  name TEXT NOT NULL, role TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_pp_project ON project_person(project_id);
CREATE TABLE IF NOT EXISTS issue_project (
  issue_id INTEGER NOT NULL, project_id INTEGER NOT NULL,
  PRIMARY KEY (issue_id, project_id));
-- 이슈↔마일스톤 연결(이슈 #36). issue_project 와 같은 꼴의 join 이다 —
-- 이슈는 프로젝트를 여러 개 달 수 있고 마일스톤은 프로젝트 하나에 매이므로,
-- 연결도 다중이 자연스럽다. **불변식: 연결된 마일스톤의 프로젝트는 그 이슈에
-- 연결돼 있어야 한다** — 안 그러면 마일스톤 잔여 건수가 그 프로젝트와 무관한
-- 이슈를 센다. 쓰기(set_issue_milestones)가 검증하고, 프로젝트 연결 교체·
-- 마일스톤 삭제·프로젝트 삭제가 어긋난 행을 걷어낸다.
CREATE TABLE IF NOT EXISTS issue_milestone (
  issue_id INTEGER NOT NULL, milestone_id INTEGER NOT NULL,
  PRIMARY KEY (issue_id, milestone_id));
CREATE INDEX IF NOT EXISTS idx_im_ms ON issue_milestone(milestone_id);
-- 선행 관계(이슈 #192) — iid 가 dep_id 를 선행으로 기다린다.
CREATE TABLE IF NOT EXISTS issue_dep (
  issue_id INTEGER NOT NULL,
  dep_id   INTEGER NOT NULL,
  created  TEXT NOT NULL,
  proposed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (issue_id, dep_id));
CREATE INDEX IF NOT EXISTS idx_dep_dep ON issue_dep(dep_id);
-- 진단 탭 무시 기억(이슈 #51) — "서로 다른 일" 판정 쌍. (a,b) 는 a<b 로
-- 정규화해 저장한다 — similar_pairs 필터가 순서 무관하게 맞도록.
CREATE TABLE IF NOT EXISTS scan_dismiss (
  a INTEGER NOT NULL, b INTEGER NOT NULL,
  created TEXT NOT NULL,
  PRIMARY KEY (a, b));
-- 배치 잡(이슈 #68 5항) — 주기 업무의 트리거 정의. 잡 하나 = 유닛 둘이던
-- systemd 직박기(weekly-report.timer/service)를 뒤집어, **유닛 하나**(batch.timer)가
-- 이 표를 읽는다. `key` 는 시드 멱등 키다 — 코드가 심는 잡을 두 번 심지 않는다.
-- dow: '*'(매일) 또는 요일 콤마(월=0 … 일=6), at: 'HH:MM'.
-- last_run 은 **소진한 슬롯**('YYYY-MM-DD HH:MM')이지 마지막 실행 시각이 아니다 —
-- 시각으로 두면 10분 timer 가 같은 아침에 잡을 여섯 번 띄운다.
CREATE TABLE IF NOT EXISTS batch_job (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  dow TEXT NOT NULL DEFAULT '*',
  at TEXT NOT NULL DEFAULT '09:00',
  action TEXT NOT NULL DEFAULT 'session',
  payload TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run TEXT,
  last_status TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS batch_run (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL, at TEXT NOT NULL,
  slot TEXT NOT NULL DEFAULT '',
  ok INTEGER NOT NULL DEFAULT 0,
  detail TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_brun_job ON batch_run(job_id);
-- 스케줄(이슈 #146) — 잡 1행 : 스케줄 N행. **소진 슬롯을 여기가 든다.**
-- 잡에 두면 09:00 소진이 18:00 몫을 덮어 저녁 몫이 영영 안 뜬다(08-21 실측).
CREATE TABLE IF NOT EXISTS batch_schedule (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id INTEGER NOT NULL,
  dow TEXT NOT NULL DEFAULT '*',
  at TEXT NOT NULL DEFAULT '09:00',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run TEXT,
  created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bsched_job ON batch_schedule(job_id);
-- 세션 이벤트 피드(스펙 2026-08-17 C·D) — launch·auto_launch·close·reopen·
-- report 등을 시간순으로 남긴다. 이슈 삭제 후에도 행은 남는다(감사 기록이라
-- 이슈 FK CASCADE 를 걸지 않는다).
CREATE TABLE IF NOT EXISTS session_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  kind TEXT NOT NULL,
  issue_id INTEGER,
  bg_id TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '');
-- 단계 바뀜 기록(이슈 #20328 덩어리 ①, 설계서 specs/2026-12-12-flow-dash-design.md 2.2) — 쓰는 자리는
-- 콘솔 일꾼 `stagelog.sweep` 하나다. 추가 전용 감사 기록이라 session_event 와 같이 이슈 FK CASCADE 를
-- 걸지 않고 지우지 않는다. at 은 까닭 사건의 시각(못 찾으면 센 시각), noted 는 적은 시각이다.
-- 단계가 그대로인 빨강·다음 판 착지·다시 엶은 from_stage = to_stage 되돌이 줄이다.
CREATE TABLE IF NOT EXISTS issue_stage_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  at TEXT NOT NULL,
  from_stage TEXT,
  to_stage TEXT NOT NULL,
  kind TEXT NOT NULL,
  ref TEXT,
  acc TEXT NOT NULL,
  pans_left INTEGER,
  by TEXT NOT NULL,
  noted TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_stage_log_issue ON issue_stage_log(issue_id, at);
CREATE INDEX IF NOT EXISTS idx_stage_log_at ON issue_stage_log(at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_stage_log_ref ON issue_stage_log(issue_id, kind, ref) WHERE ref IS NOT NULL;
-- 머지 큐(이슈 #107 6항) — 워크트리 세션이 "머지 대기"를 등록하고, 실행은
-- 사람이 관제소 버튼으로 한다. green = 무엇이 초록인지(검증 증적 서술) —
-- 리뷰 없는 브랜치가 조용히 큐를 타면 이 판이 게이트를 무너뜨린다.
-- `repo` = 어느 저장소인가(이슈 #170, `config.MERGE_REPOS` 의 key 를 그대로
-- 담는다). **기본값 'edge' 는 추측이 아니라 사실이다** — 이 칸이 생기기 전에
-- 들어온 행은 전부 EdgeSquare 였다(워커가 저장소를 모듈 상수 하나로 알았으니
-- 다른 저장소는 애초에 등록돼도 머지될 수 없었다). 그래서 옛 행에 그 값을
-- 채우는 건 이관이 아니라 기록이다.
-- `base` 의 DDL 기본값 'develop' 에는 기대지 마라 — 저장소마다 다르다
-- (edge=develop, claude=main). 실효값은 `merge_req_create` 가 레지스트리에서
-- 채워 넣는다. 이 자리의 상수는 옛 행과의 호환용으로만 남는다.
-- **위치 기반 접근을 도입하지 마라** — `issue_commit.gh_repo` 와 똑같이, 새
-- DB 는 `repo` 가 `branch` 앞이고 마이그레이션된 DB 는 맨 뒤다(ALTER 는 뒤에
-- 붙는다). 지금은 전부 이름 접근이라 무해하지만 인덱스로 읽는 코드가 하나
-- 생기는 순간 두 DB 가 갈린다.
-- 묶기(이슈 #20701, `mergebundle`) 두 칸은 _MIGRATE_COLS 가 붙인다. pack 은 함께 묶일 수 있는 요청 번호들("3301,3302", 오름차순)이고
--   '' 면 제한 없음, 제 번호뿐이면 혼자 돈다. bundle 은 마지막으로 탄 묶음의 앞장 번호(앞장도 제 번호), 안 묶였으면 0.
-- again(이슈 #20837)도 _MIGRATE_COLS 가 붙인다. 빨강이 한 번 다시 줄을 섰다는 표시다 — JSON
--   {"why": 까닭, "tests": [[레인, 이름], …], "at": 다시 선 때}, '' 면 아직 안 섰다. 다시 돌아도 졌으면 "last"(이번 판에서 진 시험)가,
--   생략 점검의 빨강이었으면 "skip" 이, 진 판이 게이트한 브랜치 끝을 알면 "tip"(온전한 sha)이 더 든다. 다시 돈 초록의 끝이 다르면 그새
--   브랜치를 고친 것이라 앞 판의 시험을 흔들림으로 적지 않는다. 설정이 끔이라 한 판만 돌고 떨어진 요청도 진 시험을 여기 적고
--   "once": true 를 단다 — 그것은 다시 선 적이 없고 "at" 은 진 때다. detail 로 세지 않는 까닭은 무거운 시험 줄이 그 글을 새로 쓰기 때문이다.
CREATE TABLE IF NOT EXISTS merge_request (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  repo TEXT NOT NULL DEFAULT 'edge',
  branch TEXT NOT NULL,
  base TEXT NOT NULL DEFAULT 'develop',
  green TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'waiting',
  detail TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL);
-- merge_flaky: 머지 게이트가 진 테스트를 한 번 더 돌려 넘긴 일 한 건(이슈 #1322) — 게이트 출력의
--   `[<게이트>] <레인> flaky · <테스트>` 줄을 초록 게이트마다 머지 워커가 적는다. 같은 요청이 보류로 게이트를
--   다시 돌면 같은 줄이 또 나오므로 (요청·저장소·레인·테스트) 가 유일하다 — 한 머지는 한 번으로 센다.
--   `/merge` 의 「flaky 누적」 표와 이슈 올리기 문턱(`merge_worker.FLAKY_ISSUE_AT`)이 읽는다.
CREATE TABLE IF NOT EXISTS merge_flaky (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  mr_id INTEGER NOT NULL, repo TEXT NOT NULL, lane TEXT NOT NULL, test TEXT NOT NULL,
  at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_merge_flaky_uniq ON merge_flaky(mr_id, repo, lane, test);
-- merge_progress: 머지 요청 한 건의 진행 시각(이슈 #1328 D1, 결정 28 — 되돌리는 비용 높음). 요청마다 한 행이고
--   **마지막 처리 한 번**의 값이다 — 보류로 approved 에 돌아간 요청을 워커가 다시 집으면 행을 비우고 다시 적는다
--   (`merge_progress_reset`). 이 표가 생기기 전 요청은 행이 없다(화면은 `updated` 로 대신한다).
--   picked_at     워커가 요청을 집어 든 때(running 진입) — 「전체 n째」·보통 시간의 시작
--   gate_start_at 게이트 명령 예산이 시작한 때(머지 커밋 M 을 만든 뒤, `merge_worker.run_gate`) — 20분 시한의 시작
--   gate_end_at   게이트 명령이 끝난 때 · finished_at 머지됨·실패로 끝난 때
--   gate_where    local · remote · ''(게이트 전이거나 안 돎). remote 는 출력을 끝에 한꺼번에 받는다
--   gate_profile  단계 갈래(`gate_stages.profile_of` — claude · edge · '')
--   gate_skipped  1 = base 를 이미 담아 게이트를 건너뛰었다(D7)
--   gate_ok       게이트 판정(1 초록 · 0 빨강·시한·보류 · NULL 아직)
--   gate_timeout  1 = 게이트 시한 초과 · gate_note 'fallback' = 원격 인프라 실패 뒤 로컬 한 번(보통 시간에서 뺀다)
--   verdict_offset 판정 줄(블록)이 게이트 로그에서 시작하는 바이트
-- merge_stage: 그 요청의 단계 사건(D2) — (요청, 단계 이름) 하나. 이름은 `gate_stages.DEFAULT_STAGES` 의 낱말이 키다
--   (결정 6). lane=1 은 같이 도는 레인(번호 밖). result 는 run(도는 중)·done·fail·close(실패로 안 함).
--   started_at·ended_at 이 빈 행은 위치·결과만 아는 단계다(원격 게이트처럼 끝에 한꺼번에 받은 출력).
--   log_offset 은 그 단계가 게이트 로그에서 시작하는 바이트(최종 파일 기준, 도는 동안은 받은 파일 기준).
CREATE TABLE IF NOT EXISTS merge_progress (
  mr_id INTEGER PRIMARY KEY,
  picked_at TEXT, gate_start_at TEXT, gate_end_at TEXT, finished_at TEXT,
  gate_where TEXT NOT NULL DEFAULT '', gate_profile TEXT NOT NULL DEFAULT '',
  gate_skipped INTEGER NOT NULL DEFAULT 0, gate_ok INTEGER, gate_timeout INTEGER NOT NULL DEFAULT 0,
  gate_note TEXT NOT NULL DEFAULT '', verdict_offset INTEGER,
  updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS merge_stage (
  mr_id INTEGER NOT NULL, name TEXT NOT NULL, seq INTEGER NOT NULL DEFAULT 0,
  lane INTEGER NOT NULL DEFAULT 0, started_at TEXT, ended_at TEXT,
  result TEXT NOT NULL DEFAULT 'run', log_offset INTEGER,
  PRIMARY KEY (mr_id, name));
CREATE INDEX IF NOT EXISTS idx_merge_flaky_at ON merge_flaky(at);
-- merge_flaky_issue: flaky 테스트 하나에 올린 가장 새 이슈(이슈 #1322) — (저장소, 테스트) 마다 한 행이다. 그 이슈가
--   열려 있는 동안은 더 올리지 않고, 닫힌 뒤 다시 문턱에 닿으면 새 번호로 갈아 끼운다(이슈 #20837). 이슈를 지워도 행은 남는다.
CREATE TABLE IF NOT EXISTS merge_flaky_issue (
  repo TEXT NOT NULL, test TEXT NOT NULL, issue_id INTEGER NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (repo, test));
-- 커밋 기록(이슈 #139) — "이 이슈는 어떤 커밋으로 이뤄졌나". git 이 정본이고
-- 이 표는 그 사본이라, 사본을 손으로 고칠 수 있으면 정본과 갈린 사실이 조용히
-- 남는다. 그래서 **일어난 일(sha·제목·시각)은 고쳐 쓰지 않는다** — 다만
-- append-only 의 뜻은 "빈 칸을 영영 못 채운다" 가 아니다: `gh_repo` 한 칸만
-- 빈 값일 때 채우는 길이 있다(`commit_add` docstring 참조). 표시는 sha + 제목
-- 텍스트가 정본이고, sha 는 슬러그를 알면 GitHub 커밋으로 링크된다.
-- **위치 기반 접근을 도입하지 마라** — 새 DB 는 `gh_repo` 가 `recorded` 앞,
-- 마이그레이션된 DB 는 맨 뒤다(ALTER 는 뒤에 붙인다). 지금은 전부 이름 접근이라
-- 무해하지만 인덱스로 읽는 코드가 하나 생기는 순간 두 DB 가 갈린다.
-- 같은 sha 가 두 이슈에 달릴 수 있다(한 커밋이 둘을 고치는 경우) — 유니크는
-- (issue_id, sha) 쌍이다. 그 쌍의 중복 등록은 오류가 아니라 무시다(멱등):
-- 머지 워커와 CLI 가 같은 커밋을 각각 박아도 목록이 두 줄이 되면 안 된다.
CREATE TABLE IF NOT EXISTS issue_commit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  sha TEXT NOT NULL,
  subject TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL DEFAULT '',
  branch TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  gh_repo TEXT NOT NULL DEFAULT '',
  recorded TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_icommit_uniq
  ON issue_commit(issue_id, sha);
CREATE INDEX IF NOT EXISTS idx_icommit_issue ON issue_commit(issue_id);
-- 설정 KV(이슈 #113) — 머지 자동/승인 모드 등 콘솔 전역 스위치.
CREATE TABLE IF NOT EXISTS setting (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT '',
  updated TEXT NOT NULL);
-- 알림 원장(이슈 #134) — 나간 알림도, 게이트에 막힌 알림도 전부 남긴다.
-- session_event 와 같은 이유로 이슈 FK CASCADE 를 걸지 않는다(감사 기록).
CREATE TABLE IF NOT EXISTS notification (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  prio INTEGER NOT NULL DEFAULT 3,
  issue_id INTEGER,
  dedup TEXT NOT NULL DEFAULT '',
  sent INTEGER NOT NULL DEFAULT 0,
  gate TEXT NOT NULL DEFAULT '',
  read_at TEXT,
  send_error TEXT NOT NULL DEFAULT '',
  user_id INTEGER,
  cleared_at TEXT,
  refs TEXT NOT NULL DEFAULT '',
  rang INTEGER NOT NULL DEFAULT 0);
-- cleared_at(이슈 #2354) — 해소된 알림을 폰 알림판에서 거둔 때(`retract.sweep`). NULL = 아직 안 거뒀다.
-- refs(이슈 #2355) — 발송 때 싣는 해소 판정 근거(JSON 객체 글, 비면 ''). `retract` 가 읽는다.
-- rang(이슈 #20791) — 소리를 내는 방식(`sound`·`banner`)으로 간 행이면 1. `livewatch` 의 끝이 같은 소식을 또 울리지 않게 읽는다.
-- user_id·cleared_at·refs·rang 이 send_error 뒤인 이유: 옛 DB 는 _MIGRATE_COLS 의 ALTER 가 끝에 붙이므로 새 DB 도 같은 순서로 둔다.
CREATE INDEX IF NOT EXISTS idx_noti_at ON notification(at DESC);
CREATE INDEX IF NOT EXISTS idx_noti_unread ON notification(read_at);
CREATE INDEX IF NOT EXISTS idx_noti_dedup ON notification(dedup);
-- 통합검색 빈 질의의 "최근" (이슈 #346). 열람 기록은 한 사람뿐이라 (저장소, 경로)가
-- 키다 — /code 는 MERGE_REPOS 전부를 서빙하므로 경로만 키면 edge 와 claude-home 의
-- CLAUDE.md 같은 동명 경로가 한 행을 서로 덮어 링크가 남의 저장소로 간다(리뷰 수리 1).
CREATE TABLE IF NOT EXISTS code_recent (
  repo TEXT NOT NULL,
  path TEXT NOT NULL,
  at   TEXT NOT NULL,
  PRIMARY KEY (repo, path));
CREATE INDEX IF NOT EXISTS idx_code_recent_at ON code_recent(at DESC);
-- 원격 브랜치 본 기록(이슈 #1374 — spec 5.4, 결정 49·89, C40). `code_seen` 은 브랜치마다 이력이고 최근
-- `remotebranch.SEEN_HISTORY` 줄만 둔다(적을 때 같은 거래 안에서 오래된 줄을 지운다 — `codeseen.record`).
-- `branch` 는 원격 이름 그대로(`origin/for-x`), `sha` 는 40자 전부. `code_seen_hold` 는 「되돌리기」 뒤 그
-- 끝까지 적지 않는 보류로 브랜치마다 한 줄이다. 저장소에는 아무것도 쓰지 않는다(ref 없음).
CREATE TABLE IF NOT EXISTS code_seen (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  repo TEXT NOT NULL, branch TEXT NOT NULL, sha TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_code_seen_rb ON code_seen(repo, branch, id);
CREATE TABLE IF NOT EXISTS code_seen_hold (
  repo TEXT NOT NULL, branch TEXT NOT NULL, sha TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (repo, branch));
-- `/code` 지난 질의(이슈 #380). 같은 저장소의 같은 질의는 한 행이고 마지막 손잡이로
-- 갱신된다 — 같은 낱말이 스무 줄이면 "지난 질의" 가 아니라 로그다. 상한은 쓰기 쪽
-- (`search.touch_query`)이 **rowid** 로 자른다: `ts` 는 초 단위라 한 초에 여러 건이
-- 들어오면 ts 로 자르는 DELETE 가 한 행도 못 지운다(실측).
CREATE TABLE IF NOT EXISTS code_query_recent (
  repo TEXT NOT NULL,
  ref  TEXT NOT NULL,
  q    TEXT NOT NULL,
  opts TEXT NOT NULL DEFAULT '{}',
  ts   INTEGER NOT NULL,
  PRIMARY KEY (repo, q));
CREATE INDEX IF NOT EXISTS idx_code_query_recent_ts ON code_query_recent(ts DESC);
-- 통합검색 사람별 기록(이슈 #1409 T6 — 설계 4.4·4.7, 계획 결정 7·8, UX 판단 threshold-1409 결정 11). 쓰는 쪽은
-- `POST /search/open` 한 곳(`searchrecent.record_open`, 한 거래), 지우는 쪽은 `searchrecent.sweep`(보존: 연 것
-- 사람마다 500건·90일, 찾은 말 50건, 클릭 180일). `user_id` 는 팀 모드의 로그인한 사람, 개인 모드는 NULL —
-- 위 `code_recent`·`code_query_recent` 는 키에 사람이 없어 사람마다 행을 둘 수 없다(개인 모드 씨앗으로만 읽는다).
-- 시각 `at` 은 epoch 초다(보존과 frecency 가 시각 산술이다). `search_query` 는 사람·질의마다 한 행을 쓰는 쪽이
-- 지키고(지우고 넣기) 기본 키로 두지 않는다 — NULL 사람 열은 기본 키에서 서로 다른 값이라 겹침을 못 막는다.
-- `search_click` 의 `sid` 는 창 열림 하나, `act` 는 open·newtab·copy, `q` 는 정규화한 질의다 — 세는 규칙은
-- 읽을 때 적용한다(다른 규칙으로 지난 기록을 다시 셀 수 있게).
CREATE TABLE IF NOT EXISTS search_open (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  key TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  href TEXT NOT NULL DEFAULT '',
  q TEXT NOT NULL DEFAULT '',
  at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_search_open_user ON search_open(user_id, at);
CREATE TABLE IF NOT EXISTS search_query (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  q TEXT NOT NULL,
  at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_search_query_user ON search_query(user_id, q);
CREATE TABLE IF NOT EXISTS search_click (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  sid TEXT NOT NULL DEFAULT '',
  q TEXT NOT NULL DEFAULT '',
  key TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '',
  act TEXT NOT NULL DEFAULT 'open',
  rank INTEGER,
  at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_search_click_user ON search_click(user_id, at);
-- 관제소 키 사용 날(이슈 #2346) — 사람·날·키마다 한 행만. 지표가 원시 누름 횟수가 아니라 「쓴 날 수」라서
-- (ux 프로필 2절 — 하루 2만 건 날이 섞인다) 같은 날 같은 키는 몇 번 눌러도 한 행이다. 쓰는 쪽은 `POST /keys/used`
-- 한 곳(`keyuse.record`, `INSERT OR IGNORE`), 읽는 쪽은 `bin/key-days`. `user_id` 는 지금 늘 0 이다(사람을 심는
-- 자리는 판 C 팀 동기화 몫, `auth.acting_user`) — NULL 이면 기본 키에서 서로 다른 값이라 같은 날 겹침을 못 막는다(위 `search_query` 주석).
-- `day` 는 콘솔 지역 날짜 `YYYY-MM-DD`. `keys.js` 가 보내는 이름은 고정 넷과 메뉴 칸 수만큼의 `g:` 라 행이 하루 수십 줄로
-- 묶여 보존 정리를 두지 않는다(토큰을 쥔 쪽이 손으로 보내는 `g:` 이름은 이 셈 밖이다).
CREATE TABLE IF NOT EXISTS key_use (
  user_id INTEGER NOT NULL DEFAULT 0,
  day TEXT NOT NULL,
  key TEXT NOT NULL,
  PRIMARY KEY (user_id, day, key));
-- 이슈 화면 세션 대화(이슈 #769) — 사용자가 이슈 상세 패널에서 발사 세션에 보낸 글.
-- 이름이 issue_chat 이 아닌 까닭: 그 이름은 구글 채팅 전달(이슈 #596, google 플러그인 표)이 먼저 쓴다.
-- 우편함(codeinbox)은 전달 7일 뒤 우편을 지우므로 내 글의 정본은 여기다. 전달 상태는
-- 저장하지 않는다 — 조각을 그릴 때마다 우편함에서 읽는다(GET 은 아무것도 안 쓴다).
-- 이슈를 지워도 남긴다(issue_log 와 같은 운명). mode 는 session|resume, fids 는 함께
-- 저장한 이슈 첨부 번호를 쉼표로 이은 것, created 는 _now() 형식(로컬, 시간대 없음).
CREATE TABLE IF NOT EXISTS issue_session_chat (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  sid TEXT NOT NULL,
  mid TEXT NOT NULL,
  mode TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  fids TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'sent',
  reason TEXT NOT NULL DEFAULT '',
  resend_of INTEGER,
  updated TEXT NOT NULL DEFAULT '',
  child_id INTEGER,
  once TEXT NOT NULL DEFAULT '',
  due TEXT NOT NULL DEFAULT '',
  via TEXT NOT NULL DEFAULT '',
  voice_dur INTEGER NOT NULL DEFAULT 0,
  stt_then TEXT NOT NULL DEFAULT '',
  stt_ratio REAL NOT NULL DEFAULT 0,
  fate TEXT NOT NULL DEFAULT '',
  fate_row INTEGER);
-- state·reason·resend_of·updated(이슈 #2112) — 보낸 글의 전달 상태 자리. 판 1 은 sent 와 updated=created 만 쓴다.
-- 칸이 created 뒤인 이유: 옛 DB 는 _MIGRATE_COLS 의 ALTER 가 끝에 붙이므로 새 DB 도 같은 순서로 둔다.
-- child_id·once(이슈 #20111 판 3) — 조수 대화에서 임시 조수에게 준 글의 자식 이슈 번호와, 같은 맡기기가 두 번 와도 한 행만
-- 서게 하는 클라이언트 열쇠(16~32자 16진, 빈 값이면 열쇠 없음). 유일 색인은 `_migrate` 가 세운다(ALTER 로 붙는 칸이라).
-- due·via(이슈 #20289) — 예약 발송 행(state sched)의 보낼 시각(_now() 꼴, 빈 값 = 시각 없음)과, 예약대로 관제소가 보낸 행의 표지
-- (via='sched' — 흐름이 「09:00 예약 발송」을 단다). 임시저장(kept)·예약(sched)·들고 있는(hold) 행은 「보낸 글」이 아니다(CHAT_PRE_STATES).
-- hold 는 넘기기 전에 관제소가 몇 초 들고 있는 글이다(이슈 #20705) — due 가 넘길 시각, sid 가 사람이 고른 세션이다.
-- voice_dur·stt_then·stt_ratio(이슈 #20346) — 음성 메시지의 길이(초, 1 이상이면 음성 행), 받아쓴 뒤 할 일(send·edit), 받아쓰기
-- 배율 — (걸린 시간 − 늘 드는 15초) ÷ 길이(0 은 안 잼). 받아쓰는 중·보내기를 기다리는 행은 state stt 이고 이것도 「보낸 글」이 아니다.
-- fate·fate_row(이슈 #20705) — 그 글이 뒤에 어떻게 됐나(빈 값·stop·drop·swap·move)와, 대신한 글이나 옮겨 간 글의 행 번호.
CREATE INDEX IF NOT EXISTS idx_session_chat_issue_sid ON issue_session_chat(issue_id, sid);
CREATE INDEX IF NOT EXISTS idx_session_chat_mid ON issue_session_chat(mid);   -- 옮긴 말의 원문 찾기(이슈 #20836)
-- 통화 기록(이슈 #20871, `calllog`) — 통화 하나와 오간 말 한 줄씩. 글만 들고 소리는 어디에도 쓰지 않는다. 팀 서버로 보내지 않는다.
-- 번호를 올려도 옮기지 않고 `talk_ids` 로 합쳐 읽는다. 이슈를 지우면 함께 지운다. ended 가 빈 값이면 통화 중이다.
-- heard 는 끊긴 대답에서 들은 글자 수(NULL = 안 끊김), hand 는 맡기는 말의 자리, mid 는 실려 간 보낸 글. updated 는 초 아래까지(`calllog.stamp`).
-- 끝의 네 칸(뜻, 마지막 상태, 다시 들은 글, 그 글 자체인가)의 뜻은 `calllog` 머리. updated 뒤인 이유: 옛 DB 는 _MIGRATE_COLS 의 ALTER 가 끝에 붙인다.
-- issue_call.seed 는 아이디어 통화가 이어 가는 것의 이름(녹음 rid 나 주제 uid, 이슈 #20896)이고 처음부터 한 통화면 빈 값이다.
CREATE TABLE IF NOT EXISTS issue_call (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  who INTEGER,
  device TEXT NOT NULL DEFAULT '',
  started TEXT NOT NULL,
  ended TEXT NOT NULL DEFAULT '',
  why TEXT NOT NULL DEFAULT '',
  updated TEXT NOT NULL,
  seed TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_call_issue ON issue_call(issue_id);
CREATE TABLE IF NOT EXISTS issue_call_line (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  call_id INTEGER NOT NULL,
  who TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL,
  heard INTEGER,
  hand TEXT NOT NULL DEFAULT '',
  mid TEXT NOT NULL DEFAULT '',
  updated TEXT NOT NULL,
  mean TEXT NOT NULL DEFAULT '',
  way TEXT NOT NULL DEFAULT '',
  exact TEXT NOT NULL DEFAULT '',
  own INTEGER NOT NULL DEFAULT 0,
  typed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_call_line_call ON issue_call_line(call_id);
CREATE INDEX IF NOT EXISTS idx_call_line_mid ON issue_call_line(mid);
-- 인계 잠금(이슈 #841 spec 9.3) — 일부러 겹치는 인계 셋(handoff-relay·합격선 안
-- 이어가기·이슈 조정자 세대 교체)이 새 세대 발사에 성공하면 남긴다. 열려 있는 동안 그
-- 이슈의 다른 시작·깨움은 거절이다. 정리는 `sessguard.resolve_leases`.
CREATE TABLE IF NOT EXISTS session_lease (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, kind TEXT NOT NULL,
  old_bg TEXT NOT NULL DEFAULT '', new_bg TEXT NOT NULL DEFAULT '',
  started TEXT NOT NULL, stop_sent_at TEXT, alerted_at TEXT, closed_at TEXT);
CREATE INDEX IF NOT EXISTS idx_lease_issue ON session_lease(issue_id, closed_at);
-- 현재 이슈 조정자 칸(spec 10절) — 한 행(id=1). 칸이 비면 행이 없다.
CREATE TABLE IF NOT EXISTS coord_slot (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  sid TEXT NOT NULL DEFAULT '', bg_id TEXT NOT NULL, gen INTEGER NOT NULL,
  since TEXT NOT NULL);
-- 조각 사건 우편(spec 8절). 콘솔이 claimed_at 으로 선점해 보내고 delivered_at 을
-- 찍는다. 못 보내면 선점을 풀고 tries 를 올린다(5번째에 사람에게 한 번 알린다).
CREATE TABLE IF NOT EXISTS coord_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  coord_issue INTEGER NOT NULL, frag_issue INTEGER NOT NULL,
  kind TEXT NOT NULL, text TEXT NOT NULL, created TEXT NOT NULL,
  claimed_at TEXT, delivered_at TEXT, tries INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_coord_event_open ON coord_event(delivered_at);
-- 머지 직전 SDD 원장 사본(이슈 #1024 spec 5.5). `.superpowers/sdd/*/progress.md` 는 git 이
-- 무시하는 파일이라 워크트리와 함께 사라지고, 워크트리 보관본은 `.superpowers/` 를 담지 않고
-- 5일 뒤 지운다. 세션 목록이 끝난 회차의 태스크를 보이려면 여기 사본이 있어야 한다.
-- 같은 (워크트리, 파일, 내용)은 한 번만 — 재시도 스윕이 다시 불러도 안 쌓인다.
CREATE TABLE IF NOT EXISTS ledger_copy (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER,
  repo TEXT NOT NULL DEFAULT '',
  branch TEXT NOT NULL DEFAULT '',
  wt_path TEXT NOT NULL,
  file_path TEXT NOT NULL,
  content TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  copied_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_ledger_copy_uniq ON ledger_copy(wt_path, file_path, sha256);
CREATE INDEX IF NOT EXISTS idx_ledger_copy_issue ON ledger_copy(issue_id);
-- 팀 콘솔 P1(이슈 #1153, 하위 설계 3 의 3.1) — 저장소 등록부. 키는 프로젝트 키와 같은
-- 규칙(PROJECT_KEY_RE)이고, 해제는 enabled=0 이다(머지 기록·이슈 로그가 키를 가리켜 행을
-- 지우지 않는다). 읽고 쓰는 곳은 repos.py 한 곳이다.
CREATE TABLE IF NOT EXISTS repo (
  key TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT '', github TEXT NOT NULL DEFAULT '',
  base TEXT NOT NULL, project_id INTEGER, manifest_path TEXT NOT NULL DEFAULT '.watchdog/repo.toml',
  enabled INTEGER NOT NULL DEFAULT 1, maint_executor TEXT NOT NULL DEFAULT '',
  merge_executor TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL,
  merge_redirect TEXT NOT NULL DEFAULT '');
-- merge_redirect(이슈 #1165) = 「머지 안 받음」 — 비지 않으면 이 저장소의 머지 요청을 그 주소로 돌려보낸다(repos.merge_redirect).
-- 칸이 updated 뒤인 이유: 옛 DB 는 _MIGRATE_COLS 의 ALTER 가 끝에 붙이므로 새 DB 도 같은 순서로 둔다.
-- 실행기마다의 저장소 자리와 잰 값. manifest_text·manifest_error 는 3.1 표에 없는 칸이다 —
-- 4.1 「화면은 그 사본을 보여 준다」의 사본 자리라 더했다(명세 조립 repos.spec_of 도 이
-- 사본을 읽는다). 깨진 선언이면 깨진 원문을 남긴다(마지막 정상본으로 돌지 않는다, 결정 R6).
CREATE TABLE IF NOT EXISTS executor_repo (
  executor_id TEXT NOT NULL, repo_key TEXT NOT NULL, local_path TEXT NOT NULL DEFAULT '',
  trusted INTEGER NOT NULL DEFAULT 0, manifest_sha TEXT NOT NULL DEFAULT '',
  manifest_ok INTEGER NOT NULL DEFAULT 0, manifest_text TEXT NOT NULL DEFAULT '',
  manifest_error TEXT NOT NULL DEFAULT '', reported_at TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (executor_id, repo_key));
-- 실행기에 맡기는 일(하위 설계 2 의 3.1). state 는 queued → leased → started →
-- done·failed·refused, 또는 uncertain·cancelled. priority 0(대화·멈춤)·1(발사·재개)·2(유지관리).
CREATE TABLE IF NOT EXISTS work (
  id INTEGER PRIMARY KEY AUTOINCREMENT, executor_id TEXT NOT NULL, kind TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT 'queued',
  priority INTEGER NOT NULL DEFAULT 1, not_before TEXT, lease_until TEXT,
  issue_id INTEGER, requested_by TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_work_queue ON work(executor_id, state, priority, created);
CREATE INDEX IF NOT EXISTS idx_work_issue ON work(issue_id, kind, state);
-- 저장소별 push 감지 상태(팀 콘솔 P2, 이슈 #1155 — 하위 설계 3 의 8.2). 마지막으로 본 `origin/<base>` 끝.
-- 행이 없으면 첫 가동이다 — 기준선만 잡는다(옛 `push-state.json` 은 기본 저장소의 기준선으로 한 번 옮겨 적는다).
CREATE TABLE IF NOT EXISTS repo_push (
  repo_key TEXT PRIMARY KEY, tip TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL);
-- 사람·로그인·실행기(팀 콘솔 P3, 이슈 #1157). 개인 모드에서도 표와 씨앗 행이 생기지만 아무도 읽지 않는다.
-- kind 는 person·claude, role 은 admin·member. kind·github_id·default_executor·last_login·
-- executor.launch_cap(0 = 전역 상한을 따른다)·last_beat 는 상위 설계 4절 표에 없는 칸이다.
CREATE TABLE IF NOT EXISTS user (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL DEFAULT 'person',
  github_login TEXT NOT NULL DEFAULT '', github_id INTEGER, name TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'member', disabled INTEGER NOT NULL DEFAULT 0,
  default_executor TEXT NOT NULL DEFAULT '', last_login TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_login ON user(github_login) WHERE github_login <> '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_ghid ON user(github_id) WHERE github_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS login_session (
  id_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, csrf TEXT NOT NULL,
  created TEXT NOT NULL, last_seen TEXT NOT NULL, ip TEXT NOT NULL DEFAULT '', ua TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS executor (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL DEFAULT '',
  token_hash TEXT NOT NULL DEFAULT '', unattended INTEGER NOT NULL DEFAULT 0,
  launch_cap INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL,
  revoked_at TEXT NOT NULL DEFAULT '', last_beat TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS notification_read (
  notification_id INTEGER NOT NULL, user_id INTEGER NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY (notification_id, user_id));
CREATE TABLE IF NOT EXISTS user_setting (
  user_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL DEFAULT '',
  updated TEXT NOT NULL, PRIMARY KEY (user_id, key));
-- 사람이 이슈를 마지막으로 연 시각(이슈 #1327 결정 6, B3) — `(issue_id, user_id) → seen_at`. 이슈 상세나 그 이슈의
--   리포트를 사람이 연 GET(토큰 머리·헤드리스 제외)과 「봤음」이 적는다. 그 이슈의 리포트는 `created > seen_at` 이면
--   「안 본 리포트」다. 개인 모드는 개인 사람 하나, 팀 모드는 로그인한 사람마다다(알림 읽음 `notification_read` 와 같다).
CREATE TABLE IF NOT EXISTS issue_seen (
  issue_id INTEGER NOT NULL, user_id INTEGER NOT NULL, seen_at TEXT NOT NULL,
  PRIMARY KEY (issue_id, user_id));
-- 「여기서 묻기」(이슈 #20628) — 물음 하나가 한 행이고 `root` 는 묶음의 첫 물음 번호다. 이슈에 매이지 않아 삭제 훅이 없다.
--   읽고 쓰는 곳은 `herask_db` 하나다. `sid` 는 그 답을 낸 `claude` 세션이고 정리 때 그 기록 파일을 함께 지운다.
CREATE TABLE IF NOT EXISTS here_ask (
  id INTEGER PRIMARY KEY AUTOINCREMENT, root INTEGER NOT NULL, kind TEXT NOT NULL, face TEXT NOT NULL,
  key TEXT NOT NULL, url TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', quote TEXT NOT NULL DEFAULT '',
  qkey TEXT NOT NULL DEFAULT '', q TEXT NOT NULL DEFAULT '', m TEXT NOT NULL DEFAULT '', h TEXT NOT NULL DEFAULT '',
  x TEXT NOT NULL DEFAULT '', w TEXT NOT NULL DEFAULT '', none INTEGER NOT NULL DEFAULT 0, src TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', cost_usd REAL NOT NULL DEFAULT 0,
  est_usd REAL NOT NULL DEFAULT 0, sid TEXT NOT NULL DEFAULT '', src_hash TEXT NOT NULL DEFAULT '', part INTEGER NOT NULL DEFAULT 0,
  read TEXT NOT NULL DEFAULT '', rid TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, ended TEXT NOT NULL DEFAULT '');
-- 실행기 팀 모드(팀 콘솔 P4, 이슈 #1159). 개인 모드에서는 빈 표다.
-- session_token: 세션 토큰은 sha256 해시만 둔다. dies_at 은 맥박에서 사라지거나 issue-close 가 온 뒤
--   10분(''=산다), expires 는 발급 7일, revoked 는 즉시 폐기. id8 은 발사 기록 뒤 묶인다(''=아직).
CREATE TABLE IF NOT EXISTS session_token (
  hash TEXT PRIMARY KEY, work_id INTEGER, issue_id INTEGER, user_id INTEGER, executor_id TEXT,
  id8 TEXT DEFAULT '', issued TEXT, expires TEXT, dies_at TEXT DEFAULT '', revoked INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_session_token_id8 ON session_token(id8);
-- session_status: 맥박이 올린 세션 하나의 상태. data 는 맥박 한 세션의 JSON 그대로, received 는 콘솔이 받은 시각.
CREATE TABLE IF NOT EXISTS session_status (
  sid TEXT PRIMARY KEY, id8 TEXT, executor_id TEXT, issue_id INTEGER, work_id INTEGER,
  data TEXT, received TEXT);
-- executor_account: 공용 실행기가 맥박에 실은 계정 줄(무인 계정 풀, 이슈 #1163) — data 는 줄 하나의 JSON(정해진 여덟 칸뿐),
--   received 는 콘솔이 받은 시각. 맥박의 `accounts` 로 그 실행기 몫을 통째로 덮는다(빠진 이름은 지운다). 개인 모드에선 빈 표다.
CREATE TABLE IF NOT EXISTS executor_account (
  executor_id TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, received TEXT NOT NULL,
  PRIMARY KEY (executor_id, name));
-- session_owner: 세션 id8 의 귀속 — 그 id8 을 처음 보고한 실행기(콘솔 기록 몫이 받은 시각 기준). 한 번 적고 바꾸지
--   않는다(`sessowner`). work_id 는 그 첫 보고의 일, at 은 콘솔이 받은 시각.
CREATE TABLE IF NOT EXISTS session_owner (
  id8 TEXT PRIMARY KEY, executor_id TEXT NOT NULL, work_id INTEGER, at TEXT NOT NULL);
-- transcript_mirror: 세션 기록 거울 — 세션마다 마지막 512KB. gap=1 이면 중간이 비었다.
CREATE TABLE IF NOT EXISTS transcript_mirror (
  sid TEXT PRIMARY KEY, executor_id TEXT, end_offset INTEGER, data TEXT,
  gap INTEGER DEFAULT 0, updated TEXT);
-- merge_submission: 팀 머지 큐의 제출 한 건(팀 콘솔 P5, 이슈 #1161) — 제출 순간의 개인 develop 묶음.
--   요청이 이슈 하나가 아니라 묶음이라 merge_request 에 섞지 않는다. 개인 모드에서는 빈 표다(행이 안 생긴다).
--   requests = 묶음에 든 개인 큐 요청 번호 목록의 JSON 글자 · bundle = 제출 bundle 파일 이름 ·
--   m_sha = 지금 M(origin/<base> 에 제출을 머지한 커밋) · regate_count = 재게이트 횟수(0~2) ·
--   gated_at = 지금 m_sha 의 초록이 닿은 시각(착지 순서) · held_by = 보류한 관리자 id · reserved = 착지 예약 ·
--   work_id = 지금 맡은 일 · hold_at = 보류한 시각 · gate_work = 같은 M 의 먼저 닿은 게이트 결과(JSON) ·
--   uncertain = 머지 실행기의 착지 확인 불가 표시(시각, NULL=아님).
--   state: waiting → approved → running → landed | failed | canceled.
CREATE TABLE IF NOT EXISTS merge_submission (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  repo TEXT NOT NULL, base TEXT NOT NULL,
  requested_by INTEGER, executor TEXT NOT NULL,
  trigger TEXT NOT NULL DEFAULT 'manual',
  head_sha TEXT NOT NULL DEFAULT '', src_origin_sha TEXT NOT NULL DEFAULT '',
  commits INTEGER NOT NULL DEFAULT 0, requests TEXT NOT NULL DEFAULT '[]',
  bundle TEXT NOT NULL DEFAULT '',
  m_sha TEXT, regate_count INTEGER NOT NULL DEFAULT 0, gated_at TEXT,
  held_by INTEGER, reserved INTEGER NOT NULL DEFAULT 0, landed_sha TEXT,
  work_id INTEGER, state TEXT NOT NULL DEFAULT 'waiting', detail TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL,
  hold_at TEXT, gate_work TEXT, uncertain TEXT);
CREATE INDEX IF NOT EXISTS idx_merge_submission_open ON merge_submission(executor, repo, state);
-- perm_ask: 권한 요청 폰 답(이슈 #1992, `permask`) — 백그라운드 세션이 사람 승인을 기다리는 요청 한 건. 1회용 키는 sha256
--   hex(`key_hash`)만 두고 원문은 저장하지 않는다. state: pending → allow | deny | expired. 시각은 `_now()` 꼴(로컬).
--   개인 모드에서만 행이 생긴다.
CREATE TABLE IF NOT EXISTS perm_ask (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
  session_id TEXT NOT NULL DEFAULT '', session_name TEXT NOT NULL DEFAULT '',
  agent_type TEXT NOT NULL DEFAULT '', cwd TEXT NOT NULL DEFAULT '',
  tool_name TEXT NOT NULL DEFAULT '', tool_input TEXT NOT NULL DEFAULT '',
  command TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'pending', reason TEXT NOT NULL DEFAULT '',
  answered_at TEXT, answered_ua TEXT NOT NULL DEFAULT '',
  answers TEXT NOT NULL DEFAULT '', can_answer INTEGER NOT NULL DEFAULT 0, seen_at TEXT,
  late_why TEXT NOT NULL DEFAULT '');
-- answers·can_answer(이슈 #2112 설계 5.6) — 질문 카드(AskUserQuestion)의 패널 답(JSON 글)과 「답을 받을 수 있는
--   카드 요청」 표지. 칸이 answered_ua 뒤인 이유: 옛 DB 는 _MIGRATE_COLS 의 ALTER 가 끝에 붙이므로 새 DB 도 같은 순서로 둔다.
-- seen_at(이슈 #20020) — 이 요청을 기다리는 훅이 마지막으로 물은 시각(맥박, 권한 요청만). 아직 안 물었으면 NULL 이고 created_at 으로 읽는다.
-- late_why(이슈 #20020) — 사람 답(allow·deny)이 닿기 전에 요청이 끝난 까닭(`permask.CLOSE_REASONS` 의 글). 비었으면 늦지 않았다.
-- session_ctl: 세션 대화 패널의 멈춤·끄기 요청 기록(이슈 #2112 설계 5.7, `sessionctl`). kind stop|kill, state
--   asked → cleared(풀림 1, 사람 행동 라우트) | cancelled(멈춤 취소) | failed(끄기 요청이 안 닿음) | done(stop 만 — 다른
--   구동기가 그 자리에서 턴을 끊었다, 이슈 #20637). 문이 지운 풀림 2 와
--   세션 끝은 행을 안 고친다 — 멈춤이 걸려 있는지의 정본은 표식 파일이다. turn_prompt_id 는 그때 열린 턴의 key(없으면
--   빈 값), detail 은 kill 이면 {"pid", "unread"} JSON. 시각은 `_now()` 꼴(로컬).
--   kind relay(이슈 #20300 새 세션으로 넘어가기)는 이슈 단위 행이다 — sid '', state asked → stopping → killing → launching →
--   done | failed, detail 은 단계 JSON. 마지막 relay 행이 앞 넷이고 updated 가 300초 안이면 넘기는 중 표식(`relay_active`).
CREATE TABLE IF NOT EXISTS session_ctl (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL,
  sid TEXT NOT NULL,
  kind TEXT NOT NULL,
  turn_prompt_id TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'asked',
  detail TEXT NOT NULL DEFAULT '',
  updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_session_ctl_sid ON session_ctl(sid);
-- show: 세션이 관제소 주소로 보여 줄 것의 등록부(이슈 #20059 판 2, `showreg`). key 는 임의 128비트 16진 32자,
--   kind folder|file|port, target 은 폴더·파일이면 실제 경로·주소면 `scheme://host:port`(한 PC 의 같은 대상은 한 행, 옛 표는 `_show_by_pc` 가 다시 짓는다), workdir 는
--   주소를 쥔 프로세스의 작업 폴더(폴더·파일은 빈 값). issue 는 이슈 번호를 적어 두기만 한다 — 칸 이름에 `_id` 를 안 쓰는
--   것은 팀 올리기의 번호 바꿔 달기를 따라가지 않아서다. 30일 동안 안 연 행(`last_opened`, 없으면 `created`)은 지운다.
--   시각은 `_now()` 꼴(로컬). pid 는 포트 행의 관제소가 아니라고 잰 리슨 pid — 바뀌면 `showreg.check_live` 가 다시 묻는다
--   (판 2 Task 11, 옛 DB 는 _MIGRATE_COLS 가 끝에 붙인다). sub 는 포트 행의 첫 경로와 질의(앞 `/` 뗌, 판 4) — target 이
--   `scheme://host:port` 뿐이라 이것이 없으면 목록에서 열 때 뿌리로 간다. pc 는 대상이 있는 PC(이슈 #20676, ''=관제소 PC).
CREATE TABLE IF NOT EXISTS show (
  key TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  target TEXT NOT NULL,
  workdir TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  issue INTEGER,
  session TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL,
  last_opened TEXT NOT NULL DEFAULT '',
  pid INTEGER NOT NULL DEFAULT 0,
  sub TEXT NOT NULL DEFAULT '',
  pc TEXT NOT NULL DEFAULT '',
  UNIQUE(pc, target));
-- pc: 관제소가 일을 나눠 보내는 PC 등록부(이슈 #20228 판 2, `pcs`). name 은 영소문자·숫자·`-` 24자, ssh 는 `local`(이 머신) 또는
--   `[사용자@]호스트`. jobs run(무거운 실행만)|session(세션까지), session_slots 는 jobs=session 일 때만 0 이 아니다(작업자의 0 은 안 받는다, 관제소 PC 의
--   0 은 전체 상한만 따른다, `pcpick`). on_mode always|sometimes —
--   sometimes 는 꺼져도 알리지 않는다. rank 는 고르는 차례(작을수록 먼저). only_on_power 1 이면 전원에 꽂혔을 때만, only_on_net 은 IPv4
--   대역(빈 값 = 안 본다). off_until 은 빼 두기 끝 epoch(0 = 안 빼 둠, -1 = 다시 켤 때까지), off_by·off_at 은 누가·언제(로컬 `_now()` 꼴).
--   leaving 은 세션을 그만 받게 하는 중이면 그 걸음의 JSON, 아니면 ''(이슈 #20676, `pcleave`).
--   net_cap_gb·net_hour_gb 는 하루·1시간 트래픽 한도(GB, 0 은 제한 없음), net_over 는 넘었을 때 hold(새 일을 안 보낸다)|alert(알리기만)
--   (이슈 #20768). net_max_mbps 는 그 PC 의 받는 속도와 보내는 속도의 위끝(Mbps, 0 은 제한 없음) — `pcs.Sampler` 가 PC 의 값 파일에 맞춘다.
-- pc_move: 끊긴 작업자의 이슈를 옮기는 장부(이슈 #20676 판 7, `pcmove`). 끊긴 한 번에 PC 와 이슈마다 한 행이고 issue_id 0 은 그 PC 전체다. choice 는
--   사람이 고른 것(wait|move|seen, 안 골랐으면 ''. seen 은 꺼진 것을 봤다는 말이 든 「옮긴다」), done_at 은 옮긴 때(세션 행의 moved_at 과 같은 커밋), back_at 은 그 PC 가 돌아온 때다. back_at 이
--   비어 있는 행이 지금의 것이다. to_pc 의 빈 글은 관제소 PC 다. head·wip 은 옮길 때 쓴 커밋으로, 돌아온 것과 견준다.
--   lost_at 은 때가 아니라 적을 때 본 이음의 표지다(`pcmove._tie`) — 지금의 것과 다르면 그 PC 가 그사이 이어졌던 것이다.
CREATE TABLE IF NOT EXISTS pc_move (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pc TEXT NOT NULL,
  issue_id INTEGER NOT NULL DEFAULT 0,
  lost_at TEXT NOT NULL DEFAULT '',
  choice TEXT NOT NULL DEFAULT '',
  by TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL DEFAULT '',
  to_pc TEXT NOT NULL DEFAULT '',
  head TEXT NOT NULL DEFAULT '',
  wip TEXT NOT NULL DEFAULT '',
  done_at TEXT NOT NULL DEFAULT '',
  back_at TEXT NOT NULL DEFAULT '',
  result TEXT NOT NULL DEFAULT '',
  more TEXT NOT NULL DEFAULT '');      -- JSON — 옮겼으면 발사문에 실을 것(`pcmove._more`), 못 옮겼으면 {"stuck": 까닭의 이름, "why": 글}
CREATE UNIQUE INDEX IF NOT EXISTS idx_pc_move_now ON pc_move(pc, issue_id) WHERE back_at='';
CREATE INDEX IF NOT EXISTS idx_pc_move_issue ON pc_move(issue_id);
CREATE TABLE IF NOT EXISTS pc (
  name TEXT PRIMARY KEY,
  ssh TEXT NOT NULL,
  slots INTEGER NOT NULL DEFAULT 1,
  jobs TEXT NOT NULL DEFAULT 'run',
  session_slots INTEGER NOT NULL DEFAULT 0,
  on_mode TEXT NOT NULL DEFAULT 'always',
  rank INTEGER NOT NULL DEFAULT 100,
  only_on_power INTEGER NOT NULL DEFAULT 0,
  only_on_net TEXT NOT NULL DEFAULT '',
  wd_dir TEXT NOT NULL DEFAULT '',
  off_until INTEGER NOT NULL DEFAULT 0,
  off_by TEXT NOT NULL DEFAULT '',
  off_at TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL,
  updated TEXT NOT NULL,
  leaving TEXT NOT NULL DEFAULT '',
  net_cap_gb INTEGER NOT NULL DEFAULT 0,
  net_hour_gb INTEGER NOT NULL DEFAULT 0,
  net_over TEXT NOT NULL DEFAULT 'hold',
  net_max_mbps INTEGER NOT NULL DEFAULT 0);
-- pc_run: 무거운 실행 원장(이슈 #20228 판 3, `pcs`·`bin/pc-run`). 부른 한 번에 한 행 — 고른 PC 가 바뀌면(거절·끊김·안 받게 됨)
--   같은 행의 pc 를 고치고 note 에 까닭을 잇는다(note 가 비지 않으면 대체). pc '' 는 아직 안 고름, caller merge|batch|session,
--   state queued|running|done|failed|cancelled(failed = 기반 실패로 판정 없음). rc 는 종류 명령의 종료코드(없으면 NULL). beat 는 부른
--   쪽이 마지막으로 알린 epoch — RUN_STALE_S 넘게 묵은 queued·running 행은 도는 것으로 세지 않는다(부른 쪽이 죽었다).
--   queued 행의 pc 는 줄이 부른 PC 다(called). queued 칸은 그 행을 세운 시각이다.
--   한 줄(이슈 #20701, `heavyline`): came 은 처음 온 epoch(머지는 `merge_req_came`) — queued 칸은 줄에 선 때라 차례로 못 쓴다. called 는 부른
--   epoch(0 은 안 부름), waited 는 came 부터 처음 돌기까지 초, line 은 JSON {"tower","remote","skip"} 이고 '' 면 아직 차례를 안 물은 행이다.
--   waiter 는 붙어 기다릴 수 없는 쪽이 두고 간 자리다(`lineseat`) — merge:<요청>·job:<배치 작업>·publish:<배치 작업>, '' 면 `pc-run` 이 붙어
--   기다린다. fired 는 콘솔 펌프(`linepump`)가 부른 쪽을 이미 띄운 부름의 called 값이다(같으면 다시 안 띄운다).
--   same 은 같은 워크트리의 같은 시험인지 가르는 열쇠(`pcrun` 이 짓는다, '' 면 안 묶인다), rides 는 매인 앞 행의 id 다(0 은 안 매임) — 앞 행이
--   코드를 싣기 바로 앞에 기다리던 같은 same 의 행을 맨다(`pcs.run_fix`). 매인 행은 줄에 서지 않고, 앞 행의 결과로 닫힌 뒤에도 rides 가 남는다.
--   src_pc 는 그 행을 부른 작업자 PC 의 이름이고 '' 면 관제소 PC 다(이슈 #20676) — 줄은 그 PC 에서 본 등록부로 차례를 센다(`pcs.line_rows`).
--   칸이 beat 뒤인 이유: 옛 DB 는 _MIGRATE_COLS 의 ALTER 가 끝에 붙이므로 새 DB 도 같은 순서로 둔다.
CREATE TABLE IF NOT EXISTS pc_run (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pc TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  repo TEXT NOT NULL,
  kind TEXT NOT NULL,
  issue_id INTEGER,
  caller TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  sha TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'queued',
  rc INTEGER,
  note TEXT NOT NULL DEFAULT '',
  queued TEXT NOT NULL,
  started TEXT NOT NULL DEFAULT '',
  ended TEXT NOT NULL DEFAULT '',
  beat INTEGER NOT NULL DEFAULT 0,
  came INTEGER NOT NULL DEFAULT 0,
  called INTEGER NOT NULL DEFAULT 0,
  waited INTEGER NOT NULL DEFAULT 0,
  line TEXT NOT NULL DEFAULT '',
  waiter TEXT NOT NULL DEFAULT '',
  fired INTEGER NOT NULL DEFAULT 0,
  same TEXT NOT NULL DEFAULT '',
  rides INTEGER NOT NULL DEFAULT 0,
  src_pc TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS pc_run_live ON pc_run(state, beat);
-- deploy_state: 관제소 PC 에서 배포가 돈다는 알림(이슈 #20676) — 한 행이다. 배타는 관제소의 파일 잠금(`merge-deploy.lock`)이 하고, 이것은 그 잠금을
--   못 보는 작업자의 머지 워커가 읽는다(`merge_worker.deploy_running`). unit 은 배포하는 프로세스, at 은 시작한 epoch, beat 는 마지막으로 알린 epoch,
--   sha 는 배포하는 커밋(모르면 ''). 배포하던 것이 죽으면 행이 남으므로 beat 가 묵은 행은 안 도는 것이다.
CREATE TABLE IF NOT EXISTS deploy_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  unit TEXT NOT NULL,
  at INTEGER NOT NULL,
  beat INTEGER NOT NULL,
  sha TEXT NOT NULL DEFAULT '');
-- 바깥 도구 토큰(이슈 #20434 판 2) — 도구마다 하나. 원문은 안 두고 sha256 16진만, 하루 몫은 같은 행의 UPDATE 한 줄로 센다(tooltoken.py).
CREATE TABLE IF NOT EXISTS tool_token (
  name    TEXT PRIMARY KEY,
  scope   TEXT NOT NULL,
  hash    TEXT NOT NULL UNIQUE,
  created TEXT NOT NULL,
  off_at  TEXT NOT NULL DEFAULT '',
  last_at TEXT NOT NULL DEFAULT '',
  day     TEXT NOT NULL DEFAULT '',
  n_issue INTEGER NOT NULL DEFAULT 0,
  n_note  INTEGER NOT NULL DEFAULT 0,
  -- 폰 파일 권한(이슈 #20704) — off·list·delete. `scope` 와 따로다. `n_ask` 는 오늘 넣은 지우기 부탁 수.
  phone   TEXT NOT NULL DEFAULT 'off',
  n_ask   INTEGER NOT NULL DEFAULT 0
);
-- 모바일 앱에 이은 폰(이슈 #20594) — 폰마다 한 행. 앱 토큰은 해시만(`hash`), 허가증(`permit`)과 잠그는 열쇠(`seal_key`)는 관제소가
-- 보낼 때 써야 해서 원문이다(끊으면 비운다). `addr` 는 폰의 FCM 주소나 웹 푸시 주소 `wp:…`(이슈 #20775, 직접 보내기 — 비밀, 끊으면 비우고 죽으면 `!`+해시, `!wp:`+해시 `wppush.dead_mark` 로 바꾼다). `push_err` 는 보내기 실패 낱말(gone·permit·old_server·net·limit·no_key·push·size·relink·held), 비면 정상. applink.py.
CREATE TABLE IF NOT EXISTS app_phone (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  label    TEXT NOT NULL,
  hash     TEXT NOT NULL UNIQUE,
  seal_key TEXT NOT NULL,
  created  TEXT NOT NULL,
  last_at  TEXT NOT NULL DEFAULT '',
  off_at   TEXT NOT NULL DEFAULT '',
  server   TEXT NOT NULL DEFAULT '',
  permit   TEXT NOT NULL DEFAULT '',
  push_at  TEXT NOT NULL DEFAULT '',
  push_err TEXT NOT NULL DEFAULT '',
  addr     TEXT NOT NULL DEFAULT ''
);
-- 앱에서 치운 알림(이슈 #20594) — 표지마다 가장 늦은 때. 웹 푸시의 「이미 봄」 판정과 합쳐 읽는다(applink.seen).
CREATE TABLE IF NOT EXISTS app_seen (
  tag TEXT PRIMARY KEY,
  how TEXT NOT NULL,
  at  TEXT NOT NULL
);
-- 직접 주소의 문에 등록한 기기(이슈 #20757) — 쿠키 값은 sha256 만 둔다. 끊은 행은 `off_at` 을 적고 남긴다. devdoor.py 가 쓴다.
CREATE TABLE IF NOT EXISTS door_device (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  label   TEXT,
  hash    TEXT UNIQUE,
  created TEXT,
  last_at TEXT DEFAULT '',
  off_at  TEXT DEFAULT ''
);
-- 연결된 PC 에 바로 붙기(이슈 #20898) — 손으로 더한 서버와 윈도우 PC(`termhosts`). 등록 PC(`pc`)와 이름이 겹치지 않고 시험도 세션도
-- 받지 않는다. `kind` 는 linux·windows, `rank` 는 더한 차례다. 비밀번호와 키는 두지 않는다.
CREATE TABLE IF NOT EXISTS pc_link (
  name    TEXT PRIMARY KEY,
  kind    TEXT NOT NULL,
  host    TEXT NOT NULL,
  port    INTEGER NOT NULL,
  user    TEXT NOT NULL DEFAULT '',
  memo    TEXT NOT NULL DEFAULT '',
  rank    INTEGER NOT NULL DEFAULT 0,
  created TEXT NOT NULL DEFAULT '',
  updated TEXT NOT NULL DEFAULT ''
);
-- 터미널을 연 기록(이슈 #20898) — `dev` 는 허락한 기기 번호, `why` 는 닫힌 까닭. 친 글과 화면 글은 두지 않는다.
CREATE TABLE IF NOT EXISTS term_log (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  pc        TEXT NOT NULL,
  dev       TEXT NOT NULL DEFAULT '',
  dev_label TEXT NOT NULL DEFAULT '',
  way       TEXT NOT NULL DEFAULT '',
  opened    TEXT NOT NULL,
  closed    TEXT NOT NULL DEFAULT '',
  why       TEXT NOT NULL DEFAULT ''
);
-- 앱이 쓰이면서 스스로 확인한 것(이슈 #20594) — 폰과 낱말마다 한 행, 처음 본 때와 마지막으로 본 때. 폰을 끊어도 남긴다. applink.marks.
-- `sent`(알림을 보낸 때)만은 관제소가 적는다(applink.push_results).
CREATE TABLE IF NOT EXISTS app_mark (
  phone_id INTEGER NOT NULL,
  k        TEXT NOT NULL,
  first_at TEXT NOT NULL,
  last_at  TEXT NOT NULL,
  PRIMARY KEY (phone_id, k)
);
-- 「옮긴 파일 지우기」를 켠 폰(이슈 #20704) — 폰마다 한 행. `epoch` 는 켤 때마다 폰이 새로 짓는 번호(꺼졌으면 빈 값). 아래 셋과 함께 phonefiles.py 가 쓴다.
CREATE TABLE IF NOT EXISTS phone_watch (
  phone_id INTEGER PRIMARY KEY,
  epoch    TEXT NOT NULL DEFAULT '',
  beat_at  TEXT NOT NULL DEFAULT '',
  off_at   TEXT NOT NULL DEFAULT ''
);
-- 폰이 지켜보는 폴더(이슈 #20704) — `n`·`fp` 는 폰이 말한 파일 수와 목록 지문, `have_fp` 는 다 받은 목록의 지문, `listed_at` 은 목록이 바뀐 때. `exts` 는 쉼표로 이은 소문자.
CREATE TABLE IF NOT EXISTS phone_folder (
  phone_id  INTEGER NOT NULL,
  fid       TEXT NOT NULL,
  path      TEXT NOT NULL,
  exts      TEXT NOT NULL,
  keep      INTEGER NOT NULL,
  state     TEXT NOT NULL,
  n         INTEGER NOT NULL DEFAULT 0,
  fp        TEXT NOT NULL DEFAULT '',
  have_fp   TEXT NOT NULL DEFAULT '',
  listed_at TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (phone_id, fid)
);
-- 그 폴더의 파일(이슈 #20704) — 목록 지문(`fp`)마다 따로 모인다. `phone_folder.have_fp` 의 것만 보이는 목록이다. `mtime` 은 폰이 준 밀리초.
CREATE TABLE IF NOT EXISTS phone_file (
  phone_id INTEGER NOT NULL,
  fid      TEXT NOT NULL,
  fp       TEXT NOT NULL,
  name     TEXT NOT NULL,
  size     INTEGER NOT NULL,
  mtime    INTEGER NOT NULL,
  PRIMARY KEY (phone_id, fid, fp, name)
);
-- 내 도구가 넣은 지우기 부탁(이슈 #20704) — `state` 는 wait·deleted·gone·differs·failed, `by_phone` 은 폰이 말한 결과면 1(관제소가 닫은 것은 0 이라 폰의 말이 이긴다). 끝난 지 90일이면 지운다.
CREATE TABLE IF NOT EXISTS phone_ask (
  rid         TEXT PRIMARY KEY,
  tool        TEXT NOT NULL,
  key         TEXT NOT NULL,
  phone_id    INTEGER NOT NULL,
  fid         TEXT NOT NULL,
  epoch       TEXT NOT NULL,
  folder      TEXT NOT NULL,
  name        TEXT NOT NULL,
  size        INTEGER NOT NULL,
  sha1        TEXT NOT NULL DEFAULT '',
  sha256      TEXT NOT NULL DEFAULT '',
  place       TEXT NOT NULL DEFAULT '',
  asked_at    TEXT NOT NULL,
  state       TEXT NOT NULL DEFAULT 'wait',
  why         TEXT NOT NULL DEFAULT '',
  by_phone    INTEGER NOT NULL DEFAULT 0,
  done_at     TEXT NOT NULL DEFAULT '',
  keep_until  TEXT NOT NULL DEFAULT '',
  restored_at TEXT NOT NULL DEFAULT '',
  UNIQUE (tool, key)
);
-- 폰 공유로 넣고 실제로 보낸 대화(이슈 #20652) — 보낼 때마다 한 행. 「어디에 넣을까」의 「자주 공유한 곳」이 센다. 90일이 지난 행은 쓸 때 지운다. share_page.py.
CREATE TABLE IF NOT EXISTS share_log (
  issue_id INTEGER NOT NULL,
  at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_share_log_at ON share_log(at);
-- 폰 알림판에 서 있는 장(이슈 #20594) — 표지마다 글에 실은 때(`at`, 밀리초)와 마지막으로 울린 때(`rang_at`). `closing` 은 0 서 있다, 1 거둘 차례,
-- 2 거뒀지만 결정 장의 울린 때가 아직 울림 간격에 든다. apppush.py.
CREATE TABLE IF NOT EXISTS app_tag (
  tag     TEXT PRIMARY KEY,
  at      TEXT NOT NULL,
  rang_at TEXT NOT NULL DEFAULT '',
  closing INTEGER NOT NULL DEFAULT 0
);
-- 폰 알림에서 누른 답(이슈 #20790) — 되돌릴 수 있는 동안 들고 있는다. `once` 는 누름마다의 표지이고 `due` 는 넘길 때(epoch 초)다. 상태는
-- `hold`·`give`(넘기는 중)·`done`·`undone`·`lost` 이고 결정 하나에 `hold`·`give` 는 한 행이다. 이 PC 에만 둔다. phoneanswer.py.
CREATE TABLE IF NOT EXISTS app_answer (
  id INTEGER PRIMARY KEY, did INTEGER NOT NULL, phone_id INTEGER NOT NULL, opt INTEGER NOT NULL DEFAULT 0,
  once TEXT NOT NULL, due REAL NOT NULL DEFAULT 0, state TEXT NOT NULL, created TEXT NOT NULL, UNIQUE (phone_id, once));
CREATE UNIQUE INDEX IF NOT EXISTS idx_app_answer_live ON app_answer(did) WHERE state IN ('hold','give');
-- 이 일 지켜보기(이슈 #20791) — 켠 것마다 한 행, `on` 은 관제소에 하나다. 상태는 `on` 지켜보는 중·`done` 일이 끝남·`over` 시간이 다 됨·
-- `off` 그만둠, `why` 는 그 까닭이다. `off` 는 `page` 화면에서 끔·`phone` 앱에서 끔·`swipe` 옛 앱에서 밀어 치움·`swap` 다른 이슈를 켬·`undo` 켠 것을
-- 되돌림·`gone` 이슈가 지워짐, `over` 는 `time`, `done` 은 끝의 갈래(`landed`·`nomerge`·`handoff`·`dropped`, `livewatch._ENDS`)다. `prev` 는 밀어낸 행의 id
-- (되돌리기로 되살린 행은 -1). `tries` 는 끝 글을 다시 보낸 횟수. 이 PC 에만 둔다. livewatch.py.
CREATE TABLE IF NOT EXISTS live_watch (
  id INTEGER PRIMARY KEY, issue_id INTEGER NOT NULL, began TEXT NOT NULL, until TEXT NOT NULL, state TEXT NOT NULL,
  why TEXT NOT NULL DEFAULT '', ended TEXT NOT NULL DEFAULT '', prev INTEGER NOT NULL DEFAULT 0,
  mood TEXT NOT NULL DEFAULT '', since TEXT NOT NULL DEFAULT '', step INTEGER NOT NULL DEFAULT 0,
  sent_print TEXT NOT NULL DEFAULT '', sent_at TEXT NOT NULL DEFAULT '', rang_at TEXT NOT NULL DEFAULT '',
  tries INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS idx_live_watch_on ON live_watch(state) WHERE state='on';
-- 그 글을 폰이 어떻게 그렸나(이슈 #20791) — 폰마다 한 행. `bar` 는 막대까지 그림, `blocked` 는 폰이 알림 갈래를 막음.
CREATE TABLE IF NOT EXISTS live_drawn (
  phone_id INTEGER PRIMARY KEY, watch_id INTEGER, at TEXT, bar INTEGER, blocked INTEGER);
-- 한눈 알림을 켠 폰(이슈 #20886) — 켠 폰만 한 행이고 끄거나 폰을 끊으면 지운다. `pc` 는 그 폰이 이 관제소의 PC 부하를 정말 보이고 있나, `at` 은
-- 마지막으로 켜졌다고 알린 때, `sent_at`·`sent_print` 는 마지막으로 보낸 때와 그 글의 지문(`glance.mark`)이다. 이 PC 에만 둔다. glance.py.
CREATE TABLE IF NOT EXISTS glance_phone (
  phone_id INTEGER PRIMARY KEY, pc INTEGER NOT NULL, at TEXT NOT NULL, sent_at TEXT NOT NULL DEFAULT '',
  sent_print TEXT NOT NULL DEFAULT '');
-- 일반 대화(이슈 #20544) — 대화 행(`issue.kind='chat'`)만의 값: 보관·고정·읽음·이슈로 바꾼 때·못 띄움·기다리는 글·목록이 쓰는 마지막 답과 상태.
-- 값과 동작은 plainchat.py. `nonce` 는 화면이 만든 열쇠라 같은 열쇠의 두 번째 만들기가 같은 번호를 받는다.
CREATE TABLE IF NOT EXISTS plain_chat (
  issue_id INTEGER PRIMARY KEY, nonce TEXT NOT NULL DEFAULT '', created TEXT NOT NULL,
  archived_at TEXT NOT NULL DEFAULT '', pinned_at TEXT NOT NULL DEFAULT '', read_at TEXT NOT NULL DEFAULT '',
  promoted_at TEXT NOT NULL DEFAULT '', promoted_told INTEGER NOT NULL DEFAULT 0, old_title TEXT NOT NULL DEFAULT '',
  fail_kind TEXT NOT NULL DEFAULT '', fail_text TEXT NOT NULL DEFAULT '', fail_bg TEXT NOT NULL DEFAULT '',
  hold_at TEXT NOT NULL DEFAULT '',
  last_at TEXT NOT NULL DEFAULT '', last_who TEXT NOT NULL DEFAULT '', last_text TEXT NOT NULL DEFAULT '',
  turn TEXT NOT NULL DEFAULT '', turn_at TEXT NOT NULL DEFAULT '', src_mtime REAL NOT NULL DEFAULT 0,
  pushed_at TEXT NOT NULL DEFAULT '',
  first_text TEXT, recalled_at TEXT NOT NULL DEFAULT '');   -- `recalled_at` 은 기다리던 글을 거둔 때. `first_text` 는 사람의 첫 글. 이슈가 되면 `issue.body` 는 세션이 쓴 본문으로 바뀐다. NULL 이면 모른다(`issue.body` 로 읽는다)
CREATE UNIQUE INDEX IF NOT EXISTS idx_plain_chat_nonce ON plain_chat(nonce) WHERE nonce <> '';
-- DB 문을 지난 커밋의 번호(이슈 #20676). 답을 잃은 여는 쪽이 다시 이어 이 번호가 있는지 물어 커밋이 됐는지를 정한다. 문이 하루 지난
-- 행을 지운다. `WITHOUT ROWID` 라야 이 행을 넣는 일이 여는 쪽의 `last_insert_rowid()` 를 안 바꾼다.
CREATE TABLE IF NOT EXISTS door_commit (id TEXT PRIMARY KEY, at TEXT) WITHOUT ROWID;
-- 「전체 지도」의 하루 한 행(이슈 #20806, `issuemap_job`). 좌표(`body`)와 이름(`names`)을 두 칸으로 가른 까닭: 이름 짓기가 이름만 써서
-- 좌표를 다시 쓰는 일이 없게 한다.
CREATE TABLE IF NOT EXISTS map_day (day TEXT PRIMARY KEY, made_at TEXT NOT NULL, body TEXT NOT NULL, names TEXT NOT NULL DEFAULT '{}');
"""

# 본문 색인 바뀜 일지(이슈 #2142). 색인기(`indexer._sync_tracker`)는 지난번 뒤에 적힌 번호만 읽고, 그 행만 다시 들인다.
# `updated` 를 기준으로 삼지 않은 이유: 태그·본문·rank 를 고치는 쓰기 다수가 `updated` 를 안 올린다. 트리거라 어느 연결,
# 어느 프로세스의 쓰기든 적힌다. tbl 은 `issue`(이슈 행만) · `issue+logs`(제목·kind 가 바뀌었거나 지워졌다 — 로그
# 문서의 라벨과 보임이 따라 바뀐다) · `log` · `project`. 1000번째마다 20000개 앞을 잘라 낸다 — 색인기가 그만큼 밀렸으면
# 번호 틈을 보고 전수 비교로 돌아간다. `_migrate`(칸 이관) 뒤에 돈다: 트리거가 `kind` 칸을 본다.
JOURNAL_KEEP = 20000
JOURNAL_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS search_journal (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  tbl TEXT NOT NULL,
  rid INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS sj_prune AFTER INSERT ON search_journal WHEN NEW.seq % 1000 = 0
BEGIN DELETE FROM search_journal WHERE seq <= NEW.seq - {JOURNAL_KEEP}; END;
CREATE TRIGGER IF NOT EXISTS sj_issue_ins AFTER INSERT ON issue
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('issue', NEW.id); END;
CREATE TRIGGER IF NOT EXISTS sj_issue_upd AFTER UPDATE ON issue
BEGIN INSERT INTO search_journal(tbl, rid) VALUES (
  CASE WHEN OLD.title IS NOT NEW.title OR OLD.kind IS NOT NEW.kind OR OLD.id IS NOT NEW.id
       THEN 'issue+logs' ELSE 'issue' END, OLD.id);
  INSERT INTO search_journal(tbl, rid) SELECT 'issue+logs', NEW.id WHERE OLD.id IS NOT NEW.id; END;
CREATE TRIGGER IF NOT EXISTS sj_issue_del AFTER DELETE ON issue
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('issue+logs', OLD.id); END;
CREATE TRIGGER IF NOT EXISTS sj_log_ins AFTER INSERT ON issue_log
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('log', NEW.id); END;
CREATE TRIGGER IF NOT EXISTS sj_log_upd AFTER UPDATE ON issue_log
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('log', OLD.id);
  INSERT INTO search_journal(tbl, rid) SELECT 'log', NEW.id WHERE OLD.id IS NOT NEW.id; END;
CREATE TRIGGER IF NOT EXISTS sj_log_del AFTER DELETE ON issue_log
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('log', OLD.id); END;
CREATE TRIGGER IF NOT EXISTS sj_project_ins AFTER INSERT ON project
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('project', NEW.id); END;
CREATE TRIGGER IF NOT EXISTS sj_project_upd AFTER UPDATE ON project
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('project', NEW.id); END;
CREATE TRIGGER IF NOT EXISTS sj_project_del AFTER DELETE ON project
BEGIN INSERT INTO search_journal(tbl, rid) VALUES ('project', OLD.id); END;
"""

# PC 의 이름이 드는 칸 → 빈 글의 뜻(이슈 #20676). 관제소를 옮길 때 `hubturn.turn` 이 이것을 보고 뒤집는다. 새 칸은 여기 적는다(`tests/test_hubturn.py`).
#   hub       관제소 PC
#   moved     `moved_at` 이 있으면 관제소 PC, 없으면 안 옮겼다
#   decided   옮긴 행(`done_at`)이면 관제소 PC, 아니거나 갈 곳을 안 정한 옮김(`more` 의 `first`)이면 안 정했다
#   waiting   관제소 PC. 결과를 기다리는 줄(`FAR_WAIT`)의 PC 는 부탁을 받은 장부의 자리다
#   name      아직 안 골랐다. 관제소 PC 도 이름으로 적어 안 뒤집는다
PC_CELLS = {
    ("issue_session", "pc"): "hub", ("issue_session", "moved_to"): "moved",
    ("bg_launch", "pc"): "hub", ("launch_sched", "pc"): "hub", ("launch_ask", "pc"): "hub",
    ("merge_request", "pc"): "hub", ("repo", "home"): "hub", ("show", "pc"): "hub",
    ("pc_move", "pc"): "hub", ("pc_move", "to_pc"): "decided",
    ("batch_run", "pc"): "waiting", ("pc_run", "src_pc"): "hub", ("pc_run", "pc"): "name",
    ("term_log", "pc"): "name",      # 터미널 연 기록(이슈 #20898) — 붙은 PC 의 이름 그대로다
}

# 마이그레이션 대상 — 옛 DB에 없는 컬럼만 ALTER 로 더한다(멱등).
_MIGRATE_COLS = {
    "issue_call": (("seed", "TEXT NOT NULL DEFAULT ''"),),      # 이어 가는 아이디어 통화(이슈 #20896) — 뜻은 표의 주석
    # 알아들은 뜻과 다시 들은 글(이슈 #20871) — 뜻은 `calllog` 머리.
    "issue_call_line": (
        ("mean", "TEXT NOT NULL DEFAULT ''"),
        ("way", "TEXT NOT NULL DEFAULT ''"),
        ("exact", "TEXT NOT NULL DEFAULT ''"),
        ("own", "INTEGER NOT NULL DEFAULT 0"),
        ("typed", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "pc": (("leaving", "TEXT NOT NULL DEFAULT ''"),         # 세션을 그만 받게 하는 중(이슈 #20676)
           ("net_cap_gb", "INTEGER NOT NULL DEFAULT 0"),    # 트래픽 한도 셋(이슈 #20768) — 뜻은 `pc` 표의 주석
           ("net_hour_gb", "INTEGER NOT NULL DEFAULT 0"),
           ("net_over", "TEXT NOT NULL DEFAULT 'hold'"),
           ("net_max_mbps", "INTEGER NOT NULL DEFAULT 0")),
    # 무거운 시험 한 줄(이슈 #20701) — 뜻은 `pc_run` 표의 주석.
    "pc_run": (
        ("came", "INTEGER NOT NULL DEFAULT 0"),
        ("called", "INTEGER NOT NULL DEFAULT 0"),
        ("waited", "INTEGER NOT NULL DEFAULT 0"),
        ("line", "TEXT NOT NULL DEFAULT ''"),
        ("waiter", "TEXT NOT NULL DEFAULT ''"),
        ("fired", "INTEGER NOT NULL DEFAULT 0"),
        ("same", "TEXT NOT NULL DEFAULT ''"),
        ("rides", "INTEGER NOT NULL DEFAULT 0"),
        ("src_pc", "TEXT NOT NULL DEFAULT ''"),
    ),
    # 사본 콘솔 거르기(이슈 #20059 판 2 Task 11) — 등록 때 잰 리슨 pid. 판 2 의 앞 회차 DB 에는 없다.
    "show": (
        ("pid", "INTEGER NOT NULL DEFAULT 0"),
        ("sub", "TEXT NOT NULL DEFAULT ''"),          # 포트 행의 첫 경로(판 4)
        ("pc", "TEXT NOT NULL DEFAULT ''"),           # 대상이 있는 PC(이슈 #20676), ''=관제소 PC
    ),
    # 구동기 칸(이슈 #20632) — ''=Claude. `issue_session` 쪽은 발사 원장의 값을 베낀다(`add_session`·`attach_session`).
    # pc 는 세션이 사는 PC(이슈 #20676), ''=관제소 PC. 옛 행은 고치지 않는다.
    "bg_launch": (("driver", "TEXT NOT NULL DEFAULT ''"), ("pc", "TEXT NOT NULL DEFAULT ''")),
    # 「머지 안 받음」(이슈 #1165 A6) — 전환 뒤 개인 콘솔의 `edge` 등록이 머지 요청을 팀 콘솔로 돌려보낸다.
    "repo": (
        ("merge_redirect", "TEXT NOT NULL DEFAULT ''"),
        # 팀 레포 표시(이슈 #2294 판 B 2.4) — 서버 행은 모두 1, 콘솔 행은 판 C 가 받은 팀 레포에 채운다.
        ("team", "INTEGER NOT NULL DEFAULT 0"),
        # 저장소의 집(이슈 #20676) — 머지 워커가 돌고 기준 브랜치의 원본이 있는 PC 의 이름. ''=관제소 PC.
        ("home", "TEXT NOT NULL DEFAULT ''"),
    ),
    "issue": (
        ("kind", "TEXT NOT NULL DEFAULT 'normal'"),
        ("requester", "TEXT NOT NULL DEFAULT ''"),
        ("channel", "TEXT NOT NULL DEFAULT ''"),
        ("promised", "TEXT"),
        ("size", "TEXT"),
        ("rank", "INTEGER"),
        ("project_id", "INTEGER"),
        ("parent_id", "INTEGER"),
        # 이 이슈가 나온 처음 쪽 이슈(이슈 #20134 판 2) — 세션이 곁에서 만든 이슈를 그 세션이 하던 이슈에 잇는다. 만들 때 한 번만
        # 채우고(`create`·`_resolve_from`) 부모 칸과는 따로다. 이 PC 칸, 팀 서버와 주고받지 않는다(`SHARED_ISSUE_FIELDS` 밖),
        # 지우기·올리기가 함께 고친다.
        ("from_id", "INTEGER"),
        # 일정 화면(이슈 #49). started_at 은 doing **첫** 전이의 실측 박제,
        # sched '' = 자동 편성 · 'off' = 일정제외(용량 미소비),
        # plan_days = 수동 기간(일, NULL=자동 계산).
        ("started_at", "TEXT"),
        ("sched", "TEXT NOT NULL DEFAULT ''"),
        ("plan_days", "REAL"),
        # PIN(이슈 #70 8항) — 상태 무관 목록 최상위 노출. 정렬 반영은
        # /issues 렌더 계층에서만 한다(_ORDER 불변 — 아래 set_pinned 주석).
        ("pinned", "INTEGER NOT NULL DEFAULT 0"),
        # 고정 구획 안 순서(이슈 #20011) — 고정하면 끝에 붙고(지금 최댓값 + 1) 해제하면 NULL. 사람이 끌어 바꿀 때까지
        # 그대로다. pinned 와 같은 계약으로 **`_ORDER`·`_QUEUE_ORDER` 에 넣지 않는다**(set_pinned 주석) — 정렬은
        # 그리는 층(`pin_key`)만 한다. NULL 인 옛 고정은 구획 앞에 선다(새 고정이 그 뒤에 붙는다).
        ("pin_rank", "INTEGER"),
        # 판 짜기(이슈 #115) — 컨텍스트 축 예상 판 수. NULL=미산출.
        # size(시간 축)와 별개 축이다 — 어긋남 판정은 size_sessions_mismatch.
        ("sessions", "INTEGER"),
        # 처리 주체(이슈 #200). '' = 미정 · 'me' = 직접 · 'claude' = 위임 큐 대상.
        ("owner", "TEXT NOT NULL DEFAULT ''"),
        # 분류 제안(이슈 #200) — 확정 owner 와 따로 둔다. 값은 ''/'claude'.
        # 큐 조회(claude_queue)는 이 칸을 절대 안 읽는다 — 오제안이 큐에 못 들어간다.
        ("owner_hint", "TEXT NOT NULL DEFAULT ''"),
        # 유지보수 표기(이슈 #189 5항) — 기술지원시스템(support_reg) 등록
        # 대상 식별. support_url 은 등록 후 그 건의 바로가기(https?:// 만 —
        # href 가 되는 값이라 스킴을 입력에서 받으면 javascript: 가 산다,
        # issue_commit.gh_repo 와 같은 이유로 저장 게이트가 거른다).
        ("maint", "INTEGER NOT NULL DEFAULT 0"),
        ("support_url", "TEXT NOT NULL DEFAULT ''"),
        # 출처(이슈 #619) — **누가 어디서 만들었나**다. 바로 위 `source`·
        # `source_url`·`requester`·`channel` 과 섞지 마라: 저건 *무엇에서
        # 땄나*(dedup 키·원본 링크)고 이건 *만든 경로*다.
        # src_kind = SRC_KINDS 어휘 · src_detail = 사람이 읽는 한 줄 ·
        # src_session = 만든 세션의 bg id8(없으면 빈 값).
        # 빈 문자열 기본값이 곧 **옛 행의 표식**이다 — 소급 복원은 안 하기로
        # 했으므로(사용자 결정 "앞으로 것만") 화면이 그 값을 '출처 미상'으로
        # 읽는다. 새로 만들어지는 행은 빈 src_kind 로 못 들어온다(create 참조).
        ("src_kind", "TEXT NOT NULL DEFAULT ''"),
        ("src_detail", "TEXT NOT NULL DEFAULT ''"),
        ("src_session", "TEXT NOT NULL DEFAULT ''"),
        # 짝 기록(이슈 #20161 판 2) — 이 이슈를 만들게 한 사람 글의 번호(`config.SRC_MID_RE`, 없으면 빈 값). 이슈 목록의
        # 「내 요청」 칩과 내 글 찾기(`widefind`), 누가 바란 이슈인가(`asker_of`)가 이 값을 읽는다. 이 PC 의 칸이라 팀 서버와 주고받지 않는다(`src_session` 과 같다).
        ("src_mid", "TEXT NOT NULL DEFAULT ''"),
        # 종료 유형(이슈 #703) — '' | '완료' | '절단' | '인계'.
        # 글로벌 룰 "종료는 완료·절단·인계 셋뿐이고 절단은 미완이 아니다" 를
        # 컬럼으로 내린 것이다. 어휘를 늘리지 마라.
        ("end_kind", "TEXT NOT NULL DEFAULT ''"),
        # 기한부 보관(이슈 #712) — 'YYYY-MM-DD' 한 칸. NULL = 보관 안 함.
        #
        # **상태가 아니다.** STATES 에 'archived' 를 더하지 마라 — 상태로
        # 만들면 open/doing/hold/done 네 갈래를 보는 모든 전이·집계가 어휘를
        # 하나 더 져야 하는데, 보관은 그 넷 중 어느 것과도 배타가 아니다
        # (보류인 채 보관, 열린 채 보관이 전부 정상이다).
        #
        # **가리는 조건은 `archived_until > 오늘` 하나다** — 그 날짜 **당일은
        # 이미 돌아온** 것이라 보인다. 기한 없는 보관은 없다(그러면 보관이
        # 느린 「안 함」이 된다, 사용자 결정).
        #
        # **만료돼도 안 지운다.** 그래야 「돌아옴」이 유도된다 —
        # `archived_until IS NOT NULL AND archived_until <= 오늘`. 지우는 자리는
        # 둘뿐이다: `unarchive()`(사람이 직접 되돌림)와, **이미 지난** 값을
        # 사람이 편집할 때의 `update()`(_clear_returned_archive 주석 참조).
        #
        # 가리는 일은 **뷰가 아니라 호출 지점**이 한다(`archive_visible`) —
        # `issue_task` 뷰에서 가리면 의존·중복 검사까지 눈이 머는데, 그건
        # 보관이 곧 차단 해제·중복 생성이 된다는 뜻이다.
        ("archived_until", "TEXT"),
        # 사람 칸(팀 콘솔 P3, 이슈 #1157) — **더하기만 한다**: 위 owner·requester 의 값 집합과 뜻은
        # 그대로고, 새 정수 칸이 NULL 이면 「개인 모드의 그 사람」이다.
        ("owner_user", "INTEGER"),
        ("created_by", "INTEGER"),
        # 판에 정한 발사 옵션(이슈 #1400) — '' = 정하지 않음. 자동 발사 길(머지·push·결정 재개, 닫기 다음 판,
        # 인계 후속, 합격선 안 이어달리기)이 조상 발사분보다 먼저 본다(`issues.effective_launch_opts`). 사람이
        # 누르는 이슈 상세 머리 줄 한 번 누름도 본다(`issues.manual_launch_opts`, 이슈 #1487). 「옵션 바꿔 띄우기」
        # 접이에서 고친 값은 그 자리의 선택이 이긴다. 권한 우회·알림·ctx 는 일부러 없다.
        ("launch_model", "TEXT NOT NULL DEFAULT ''"),
        ("launch_effort", "TEXT NOT NULL DEFAULT ''"),
        # 이 이슈의 방향(이슈 #20611) — `defaults.SESSION_MODES` 하나, '' = 아직 안 정함. 다음 회차의 방향은 `launchmode` 가
        # 이 칸에서 고른다. 이 PC 의 칸이라 팀 서버와 주고받지 않는다(`teamschema.SHARED_ISSUE_FIELDS` 에 없다).
        ("launch_mode", "TEXT NOT NULL DEFAULT ''"),
        # 요건 줄(이슈 #1556) — 요건 하나가 이슈 여러 건을 묶는다. is_req=1 이면 이 행이 요건이고, req_id 는
        # 이 이슈가 속한 요건의 번호다(NULL = 어느 요건에도 안 속함). 요건 자신의 req_id 는 NULL 이다.
        # req_id 는 parent_id 사슬과 별개 칸이다 — 사슬은 후속 계보고 이쪽은 묶음이라, 부모를 바꿔도 이미 찬 값은
        # 안 건드린다(create·set_parent 가 빈 칸만 채운다). recipient·mail_thread 는 요건 행의 받는 사람과
        # 메일 줄 표식이다(메일을 보내는 기능은 이 판 밖).
        ("is_req", "INTEGER NOT NULL DEFAULT 0"),
        ("req_id", "INTEGER"),
        ("recipient", "TEXT NOT NULL DEFAULT ''"),
        ("mail_thread", "TEXT NOT NULL DEFAULT ''"),
        # 팀 서버와 함께 쓰는 사람 칸(이슈 #2294 판 B 2.4) — 사람은 PC 마다 다른 `user.id` 가 아니라 GitHub 아이디
        # 글자로 오간다. created_login=등록자 · assignee=담당자(`owner_user` 와 따로) · closed_login=처리자.
        # sync_seq 는 이 이슈(덧붙는 행 포함)를 건드린 서버 일지의 마지막 순번이다(NULL = 서버를 거친 적 없음).
        ("created_login", "TEXT NOT NULL DEFAULT ''"),
        ("assignee", "TEXT NOT NULL DEFAULT ''"),
        ("closed_login", "TEXT NOT NULL DEFAULT ''"),
        ("sync_seq", "INTEGER"),
        # 장부 없는 예약(이슈 #20018) — 그때 관제소가 띄운다. resv_at=`YYYY-MM-DD`(옛 값, 08:00) 또는 `YYYY-MM-DDTHH:MM`('' = 없음, 이슈 #20485 3-2) · resv_cond=뜨면 먼저 잴 것
        # (비어도 된다) · resv_woke=깨웠는데 안 뜬 까닭(`blocked: …`·`backstop`, '' = 아직 안 깨웠다). 판 장부로 말할 수 있는 예약은
        # 장부에 있고 둘이 함께 있으면 장부가 이긴다(`reserve`). 쓰는 함수는 `resv_set`·`resv_clear`·`resv_woke` 셋뿐이다 — `_EDITABLE`
        # 에 넣으면 날짜 꼴 검사가 우회된다. 이 PC 의 칸이라 팀 서버와 주고받지 않는다(`teamschema.SHARED_ISSUE_FIELDS` 에 없다).
        ("resv_at", "TEXT NOT NULL DEFAULT ''"),
        ("resv_cond", "TEXT NOT NULL DEFAULT ''"),
        ("resv_woke", "TEXT NOT NULL DEFAULT ''"),
        # 다시 챙길 날(이슈 #20147) — 날짜는 위 `archived_until` 을 그대로 쓴다. wait_since=기다린 첫날('YYYY-MM-DD', '' = 그냥
        # 보관) · wait_note=기다리는 것(한 줄 60자). 불변식: wait_since<>'' 이면 archived_until 이 차 있다. 쓰는 함수는
        # `recheck_set`·`recheck_clear`·`recheck_restore` 셋과 닫는 전이(`update`)다 — `_EDITABLE` 에 넣지 마라. 이 PC 의 칸이라
        # 팀 서버와 주고받지 않고(`teamschema.SHARED_ISSUE_FIELDS` 에 없다), wait_note 는 어떤 로그 줄에도 적지 않는다.
        ("wait_since", "TEXT NOT NULL DEFAULT ''"),
        ("wait_note", "TEXT NOT NULL DEFAULT ''"),
        # 누가 바랐나(이슈 #20259) — `me`(사람이 바란 일)·`auto`(세션·배치가 스스로 연 이슈). 빈 값은 채우기 전이고 `me` 로 읽는다.
        # 이 PC 칸이라 `teamschema.SHARED_ISSUE_FIELDS` 밖이고 `_EDITABLE` 에도 없다 — 쓰는 길은 `create`·`fill_asker`·`set_asker`·`teampromote._send_create` 넷.
        ("asker", "TEXT NOT NULL DEFAULT ''"),
    ),
    # 로그 출처(이슈 #619 7단계) — `issue_log` 에는 행위자 칸이 **전혀** 없어서,
    # 사람이 상세 화면에서 친 로그와 세션이 `bin/issue-log` 로 남긴 로그가 DB
    # 에서 구분되지 않았다. 이슈와 **같은 세 칸·같은 유도기**다(`add_log`).
    "issue_log": (
        ("src_kind", "TEXT NOT NULL DEFAULT ''"),
        ("src_detail", "TEXT NOT NULL DEFAULT ''"),
        ("src_session", "TEXT NOT NULL DEFAULT ''"),
        ("src_user", "INTEGER"),
        # 짝 기록(이슈 #20161 판 2) — 이 줄을 남기게 한 사람 글의 번호(이슈의 `src_mid` 와 같은 뜻, 없으면 빈 값).
        ("src_mid", "TEXT NOT NULL DEFAULT ''"),
        # 팀 서버가 아는 쓴 사람의 로그인(이슈 #20519) — 서버 행(`by`)으로만 채운다(`teamapply.apply_log_row`). 개인 이슈 줄과
        # 아직 서버에 안 간 내 줄은 빈 값이고, 발사문은 빈 값을 남의 줄로 치지 않는다(`askcopy.other_writer`).
        ("by_login", "TEXT NOT NULL DEFAULT ''"),
    ),
    # 도구 토큰의 폰 파일 권한(이슈 #20704) — CREATE TABLE 끝과 같은 차례. 있던 토큰은 모두 off 다.
    "tool_token": (
        ("phone", "TEXT NOT NULL DEFAULT 'off'"),
        ("n_ask", "INTEGER NOT NULL DEFAULT 0"),
    ),
    # 폰의 직접 보내기 주소(이슈 #20594 판 2) — CREATE TABLE 끝과 같은 차례. 판 1 DB 는 빈 값으로 남는다.
    "app_phone": (
        ("addr", "TEXT NOT NULL DEFAULT ''"),
    ),
    "plain_chat": (
        ("first_text", "TEXT"),       # 대화의 첫 글(이슈 #20544) — CREATE TABLE 끝과 같은 차례
        ("recalled_at", "TEXT NOT NULL DEFAULT ''"),
    ),
    # 보낸 글의 전달 상태(이슈 #2112) — CREATE TABLE 끝과 같은 차례. 옛 행은 기본값 sent 로 남는다.
    "issue_session_chat": (
        ("state", "TEXT NOT NULL DEFAULT 'sent'"),
        ("reason", "TEXT NOT NULL DEFAULT ''"),
        ("resend_of", "INTEGER"),
        ("updated", "TEXT NOT NULL DEFAULT ''"),
        # 임시 조수에게 준 글(이슈 #20111 판 3) — 자식 이슈 번호, 같은 맡기기 열쇠
        ("child_id", "INTEGER"),
        ("once", "TEXT NOT NULL DEFAULT ''"),
        # 보내기 전 글(이슈 #20289) — 예약 시각, 예약대로 보낸 표지
        ("due", "TEXT NOT NULL DEFAULT ''"),
        ("via", "TEXT NOT NULL DEFAULT ''"),
        # 음성 메시지(이슈 #20346) — 길이(초), 받아쓴 뒤 할 일, 받아쓰기 배율
        ("voice_dur", "INTEGER NOT NULL DEFAULT 0"),
        ("stt_then", "TEXT NOT NULL DEFAULT ''"),
        ("stt_ratio", "REAL NOT NULL DEFAULT 0"),
        # 글끼리의 관계(이슈 #20705) — 그 뒤에 어떻게 됐나, 대신한 글·옮겨 간 글의 행 번호
        ("fate", "TEXT NOT NULL DEFAULT ''"),
        ("fate_row", "INTEGER"),
    ),
    "issue_session": (
        ("bg_id", "TEXT NOT NULL DEFAULT ''"),
        ("auto_next", "INTEGER NOT NULL DEFAULT 0"),
        ("ctx_max", "INTEGER NOT NULL DEFAULT 70"),
        ("model", "TEXT NOT NULL DEFAULT ''"),
        ("effort", "TEXT NOT NULL DEFAULT ''"),
        ("skip_perms", "INTEGER NOT NULL DEFAULT 0"),
        ("notify", "INTEGER NOT NULL DEFAULT 0"),
        # 권한 모드 박제(이슈 #197) — ''=지정 안 함, 'plan'=설계까지만.
        ("perm_mode", "TEXT NOT NULL DEFAULT ''"),
        # 판정(이슈 #354) — 회차 단위다. 같은 이슈의 2회차가 각각 판정된다.
        # ''=미판정 · 'ok'=됐다 · 'again'=다시(후속 발사로 이어진다).
        # **지금 이 칼럼을 새로 채우는 사람 경로는 없다**(이슈 #494 B5) —
        # 판정 화면이 2026-09-08 에 접혀(console.ABSORBED) 남은 값은 접히기
        # 전에 찍힌 기록이다. 새 값은 `verdict.handle_verdict` 를 직접 부를
        # 때만 생긴다(현재는 테스트뿐).
        ("verdict", "TEXT NOT NULL DEFAULT ''"),
        ("verdict_at", "TEXT"),
        ("verdict_note", "TEXT NOT NULL DEFAULT ''"),
        # 세션 연결(이슈 #378) — 'launch'=관제소가 발사 · 'attach'=말로 붙임 ·
        # 'commit'=커밋 훅이 붙임 · 'inherit'=이어달리기 승계 ·
        # 'repair'=머지 워커가 띄운 수리 세션(이슈 #841) ·
        # 'promote'=팀으로 올리기가 옛 번호에서 새 번호로 복사한 묶음(이슈 #20080).
        # **자동 정리 화이트리스트(owned_bg_ids)와 판정 큐(pending_verdicts)는
        # 'launch' 만 읽는다** — 손으로 띄운 세션은 사람이 다시 말을 걸 세션이라 하루를
        # 기다리고(docs/sessions.md), 그 세션의 결과는 사람이 대화로 이미 봤다.
        ("origin", "TEXT NOT NULL DEFAULT 'launch'"),
        ("attached_at", "TEXT NOT NULL DEFAULT ''"),
        # 사람 칸(팀 콘솔 P3, 이슈 #1157) — 발사한 사람과 발사가 간 실행기. NULL·'' = 개인 모드의 그 사람·로컬.
        ("user_id", "INTEGER"),
        ("executor_id", "TEXT NOT NULL DEFAULT ''"),
        # 살려 둠(팀 콘솔 P4, 이슈 #1159) — 1 이면 자동 정리가 이 세션을 닫지 않는다.
        ("keep", "INTEGER DEFAULT 0"),
        # 자동 발사가 지난 길(이슈 #20076) — `issues._auto_launch` 의 `by`(event·own·answer·queue·hand). ''=사람이 띄운
        # 발사·붙인 행·이 칸 전의 옛 행. 회차 백스톱(`issues.rounds_since_landing`)이 'answer'(결정 답 재개) 행을 뺀다.
        ("launch_by", "TEXT NOT NULL DEFAULT ''"),
        ("driver", "TEXT NOT NULL DEFAULT ''"),       # 구동기(이슈 #20632), ''=Claude
        # 세션이 사는 PC(이슈 #20676), ''=관제소 PC. 앞의 칸들이 새 DB 에서도 여기서 붙으므로 CREATE TABLE 에 적으면 차례가 갈린다.
        ("pc", "TEXT NOT NULL DEFAULT ''"),
        ("moved_at", "TEXT NOT NULL DEFAULT ''"),       # 이 회차의 이슈를 다른 PC 로 옮긴 때(이슈 #20676). `pc` 는 옛 PC 그대로다
        ("moved_to", "TEXT NOT NULL DEFAULT ''"),       # 옮긴 PC, 빈 글은 관제소 PC(moved_at 이 있을 때만 뜻이 있다)
    ),
    # 실행기 팀 모드(팀 콘솔 P4, 이슈 #1159) — hello=실행기가 소개한 JSON · bye_at=bye 받은 시각 ·
    # offline_noted=꺼짐을 알린 시각(중복 알림 방지). 시각은 모두 콘솔이 받은 시각.
    "executor": (
        ("hello", "TEXT DEFAULT ''"),
        ("bye_at", "TEXT DEFAULT ''"),
        ("offline_noted", "TEXT DEFAULT ''"),
        # 맥박이 올린 발사 자리 상태(팀 콘솔 P5, 이슈 #1161) — slots=JSON 목록, slots_at=콘솔이 받은 시각.
        ("slots", "TEXT DEFAULT '[]'"),
        ("slots_at", "TEXT"),
        # 맥박이 올린 그 실행기 머신의 워크트리 목록(이슈 #1246) — worktrees=JSON [{slug, path, repo, branch}],
        # worktrees_at=콘솔이 받은 시각. 팀 모드 `/o/<슬러그>` 와 「code-server」 바로가기가 보는 사람의 것만 읽는다.
        ("worktrees", "TEXT DEFAULT '[]'"),
        ("worktrees_at", "TEXT"),
        # 그 실행기 머신의 code-server 주소(이슈 #1246) — 맥박의 `code_server_url` 이 덮는다. 그 실행기 워크트리의 열기
        # 링크가 이 주소로 열린다(사람 하나가 실행기를 여럿 가지면 주소도 실행기마다 다르다).
        ("code_server_url", "TEXT DEFAULT ''"),
    ),
    "launch_sched": (
        ("perm_mode", "TEXT NOT NULL DEFAULT ''"),
        ("pc", "TEXT NOT NULL DEFAULT ''"),           # 띄울 PC(이슈 #20676), ''=관제소 PC
    ),
    "launch_ask": (
        ("pc", "TEXT NOT NULL DEFAULT ''"),           # 합칠 브랜치가 있는 PC(이슈 #20676), ''=관제소 PC
    ),
    "batch_job": (
        # 사용자 편집분(이슈 #130 1항) — 시드(`batch.SEED`)가 든 dow·at 을
        # **덮지 않고 옆에 둔다**. `batch_job_upsert` 는 배포마다 정의를 다시
        # 쓰므로 같은 칸에 저장하면 화면에서 바꾼 시각이 다음 배포에 조용히
        # 사라진다. NULL = 편집 없음(시드값이 곧 실효값).
        ("dow_override", "TEXT"),
        ("at_override", "TEXT"),
        # 카탈로그 참조(이슈 #146) — 무엇을 띄우는지는 코드가 든다. 여기 값이
        # CATALOG 에 없으면 run_due 가 건너뛴다(옛 SEED_KEYS 필터의 계승).
        ("catalog_key", "TEXT NOT NULL DEFAULT ''"),
        # 잡별 세션 발사 옵션(이슈 #477 Task 3). **''=지정 안 함**이고, 그때
        # `batch._launch` 가 `run_claude` 에 `None` 을 넘겨 플래그를 아예 안
        # 붙인다 — 옛 행(이 칸이 없던 시절)이 오늘 동작과 바이트 동일하게
        # 도는 근거가 이 기본값이다. 발사 카드(`issue_session.model`)의 '-'
        # 와 어휘가 다른 이유도 같다: '-' 를 쓰면 `/settings` 의
        # `launch.model` 이 배치까지 새어 들어와 이미 도는 잡의 모델이
        # 조용히 바뀐다.
        #
        # 값 검증은 화면(`batch.handle_schedules`)과 발사 직전
        # (`batch.job_launch_opts`) 두 곳이 한다 — 이 문자열은 ssh 경계를
        # 넘어 원격 셸 인자가 되므로 저장 계층은 믿을 자리가 아니다.
        ("model", "TEXT NOT NULL DEFAULT ''"),
        ("effort", "TEXT NOT NULL DEFAULT ''"),
        # 저장소 작업 행(팀 콘솔 P2, 이슈 #1155 — 하위 설계 3 의 8.1). 키는 `repo.<저장소>.<작업>` 이고
        # `catalog_key` 는 빈 값이다 — 무엇을 돌릴지는 그 저장소 선언(`origin/<base>` 커밋본)이 든다.
        # ''=카탈로그 잡. `trigger` 는 schedule(주기)·merge(머지 뒤)·push(push 뒤).
        ("repo_key", "TEXT NOT NULL DEFAULT ''"),
        ("trigger", "TEXT NOT NULL DEFAULT 'schedule'"),
        # push 훅의 대기(지연 묶기) — 돌 시각과 그때의 `origin/<base>` 끝. 대기 없음은 NULL.
        ("hook_due", "TEXT"),
        ("hook_tip", "TEXT NOT NULL DEFAULT ''"),
        # 락 밖 머지 훅(`detach = true`, 이슈 #2380)의 대기에 묶인 머지 이슈 번호 — 쉼표 목록, 대기 없음은 ''.
        # 대기 시각은 `hook_due` 를 같이 쓴다(트리거가 merge 인 행에서만 이 칸이 찬다).
        ("hook_issues", "TEXT NOT NULL DEFAULT ''"),
    ),
    "batch_run": (
        # 어느 스케줄이 띄웠나(이슈 #146). 수동 실행·옛 행은 NULL.
        ("schedule_id", "INTEGER"),
        # 작업자에서 돈 몫(이슈 #20676) — 돈 PC(''=관제소 PC)와 보낸 부탁의 번호(32자). 한 회차의 줄들은 번호의 앞 24자가 같고 관제소
        # PC 의 줄은 그 24자만 든다. 다른 PC 로 안 보낸 회차는 둘 다 ''.
        ("pc", "TEXT NOT NULL DEFAULT ''"),
        ("far_id", "TEXT NOT NULL DEFAULT ''"),
    ),
    "merge_request": (
        # 어느 저장소의 브랜치인가(이슈 #170). 기본값이 곧 사실인 근거는
        # 스키마 주석 참조 — 이 칸이 없던 시절의 행은 전부 EdgeSquare 다.
        ("repo", "TEXT NOT NULL DEFAULT 'edge'"),
        # 어느 실행기가 처리하나(팀 콘솔 P2, 이슈 #1155). 개인 모드는 늘 `local` 이다.
        ("executor", "TEXT NOT NULL DEFAULT 'local'"),
        # 이 요청을 처리한 마지막 `merge_local` 일(`work.id`). 처리 전·옛 행은 NULL.
        ("work_id", "INTEGER"),
        # 누가 올렸나(팀 콘솔 P5, 이슈 #1161) — 사람 id. 옛 행·개인 모드 직접 등록은 NULL.
        ("requested_by", "INTEGER"),
        # 이 요청의 머지가 실려 착지한 제출 번호(`merge_submission.id`). 착지 전·옛 행은 NULL.
        ("submission", "INTEGER"),
        # 등록 때 브랜치 끝 sha(이슈 #1539) — 뒤에 등록하는 요청이 충돌을 예측할 때 이 요청을 이 sha 로 쌓는다
        # (`merge_predict`). 빈 값 = 이 칸이 생기기 전 행이거나 그때 브랜치를 못 읽었다 — 예측은 지금 끝으로 대신한다.
        ("head_sha", "TEXT NOT NULL DEFAULT ''"),
        # 이 머지가 끝내는 판 장부의 판 번호(이슈 #1779) — 착지하면 머지 워커가 그 판 상태 줄에 `끝남 <sha>` 를 적는다
        # (`pan_ledger.mark_landed`). 0 = 판을 끝내는 머지가 아니다(설계서·중간 저장·옛 행·팀 모드).
        ("pan", "INTEGER NOT NULL DEFAULT 0"),
        # 줄 안 당기기(이슈 #2362) — 줄 차례는 `bump DESC, id ASC`(`merge_lane_key`)다. 0 = 안 당겼다(FIFO 그대로).
        # 당기면 그 줄 approved 최댓값 + 1 이라 나중에 당긴 것이 앞선다. 누가·언제는 빈 값 = 안 당겼다.
        ("bump", "INTEGER NOT NULL DEFAULT 0"),
        ("bumped_at", "TEXT NOT NULL DEFAULT ''"),
        ("bumped_by", "TEXT NOT NULL DEFAULT ''"),
        # 한 게이트로 묶기(이슈 #20701) — 뜻은 `merge_request` 표의 주석.
        ("pack", "TEXT NOT NULL DEFAULT ''"),
        ("bundle", "INTEGER NOT NULL DEFAULT 0"),
        # 브랜치가 있는 PC(이슈 #20676), ''=관제소 PC — 등록 때 부른 명령의 PC 로 정한다(`merge_queue.caller_pc`·`shown_for`).
        # CREATE TABLE 에 안 적는 까닭은 `issue_session.pc` 와 같다.
        ("pc", "TEXT NOT NULL DEFAULT ''"),
        # 게이트 로그가 있는 작업자의 이름과 끝 글의 지문(이슈 #20676, `gatelog.mark`), ''=관제소 PC 의 것이거나 없다.
        ("gate_log", "TEXT NOT NULL DEFAULT ''"),
        # 누구 탓인지 못 가려 다시 줄을 섰나(이슈 #20837) — 뜻은 `merge_request` 표의 주석.
        ("again", "TEXT NOT NULL DEFAULT ''"),
    ),
    "issue_commit": (
        # GitHub 저장소 슬러그(이슈 #139 후속) — `org/repo` 만 담는다.
        # **URL 이 아니라 슬러그인 이유**: 이 값은 화면에서 href 가 되므로,
        # 스킴·호스트를 입력에서 받으면 `javascript:` 가 링크로 살아난다.
        # 슬러그만 받고 앞부분은 코드가 붙이면 그 표면이 아예 없다.
        ("gh_repo", "TEXT NOT NULL DEFAULT ''"),
    ),
    "issue_file": (
        # 증적(이슈 #354) — 검증 산출물(테스트·빌드 출력·캡처)과 참고자료를
        # 가른다. 판정 화면은 증적만 리포트 옆에 세운다.
        ("evidence", "INTEGER NOT NULL DEFAULT 0"),
        # 설명 한 줄(이슈 #1288) — 폰 사진(`20260916_114747.jpg`)·`report.md` 처럼
        # 이름만으론 무슨 파일인지 모른다. 빈 값 = 설명 없음(화면은 이름만 낸다).
        ("note", "TEXT NOT NULL DEFAULT ''"),
        # 첨부 바이트의 sha256(이슈 #2294 판 B 2.4) — 팀 서버가 저장할 때 채우고 콘솔은 받은 값을 넣는다. 빈 값 = 안 잼.
        ("sha256", "TEXT NOT NULL DEFAULT ''"),
    ),
    "project_file": (
        # 설명 한 줄(이슈 #1288) — issue_file.note 와 같은 칸.
        ("note", "TEXT NOT NULL DEFAULT ''"),
    ),
    "project": (
        ("app_id", "TEXT NOT NULL DEFAULT ''"),
        # 작업 브랜치(이슈 #124 1항) — 이슈 처리 세션이 어느 브랜치에서
        # 작업할지. 빈 값 = 미지정(화면·프롬프트에서 줄 자체 생략).
        ("branch", "TEXT NOT NULL DEFAULT ''"),
        # 유지보수 표기(이슈 #189 5항) — issue 쪽과 같은 두 칸.
        ("maint", "INTEGER NOT NULL DEFAULT 0"),
        ("support_url", "TEXT NOT NULL DEFAULT ''"),
        # 기본 저장소(이슈 #1153) — repo.key. 빈 값 = 미지정.
        ("default_repo", "TEXT NOT NULL DEFAULT ''"),
        # 팀 프로젝트 표시(이슈 #2294 판 B 2.4) — repo.team 과 같은 칸.
        ("team", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "issue_decision": (
        # 단계 칸(이슈 #1024) — 값은 STEPS 중 하나 또는 ''. 옛 행은 '' 이다.
        ("step", "TEXT NOT NULL DEFAULT ''"),
        ("answered_user", "INTEGER"),
        # 밀어둔 시각(이슈 #1936) — 사람이 `/decisions` 에서 「밀어두기」를 누른 열린 결정. NULL = 안 밀어 둠.
        # 열림 보기 맨 아래 「밀어 둔 결정」 구역으로 가고, 메뉴 배지·첫 화면 합계·재알림(`batch.wake_quiet_decisions`)에서
        # 빠진다. 이슈별 「결정 N」 알약(`open_decision_counts`)과 닫기 게이트는 그대로 센다 — 밀어 둬도 답 안 한 물음이다.
        ("deferred_at", "TEXT"),
        # 답한 사람의 GitHub 아이디(이슈 #2294 판 B 2.4) — `answered_user` 는 PC 마다 다른 번호라 서버에 싣지 않는다.
        ("answered_login", "TEXT NOT NULL DEFAULT ''"),
    ),
    "issue_report": (
        # 리포트 판정 한 문장(이슈 #703) — diff-report 의 --verdict 값을
        # HTML 안에서 꺼내 올린 것. 옛 리포트는 빈 값이고 그래도 통과한다.
        ("verdict", "TEXT NOT NULL DEFAULT ''"),
        # 요건 줄 업로드 관문(이슈 #1556) — 요건에 속한 이슈의 리포트가 받는 사람 점검을 싣고 올라오면 그 커밋,
        # 점검을 건너뛰었으면 그 이유. 둘 다 빈 값이면 관문을 안 지난 리포트다(요건 밖 이슈·옛 리포트).
        ("commit_sha", "TEXT NOT NULL DEFAULT ''"),
        ("no_change_reason", "TEXT NOT NULL DEFAULT ''"),
        # 본문 sha256 과 묶음 크기(이슈 #2294 판 B 2.4) — 팀 서버가 저장할 때 채우고 콘솔은 받은 값을 넣는다.
        # 빈 값·0 = 안 잼(옛 리포트·개인 리포트).
        ("sha256", "TEXT NOT NULL DEFAULT ''"),
        ("bundle_files", "INTEGER NOT NULL DEFAULT 0"),
        ("bundle_bytes", "INTEGER NOT NULL DEFAULT 0"),
    ),
    # 「했다」를 누른 사람의 GitHub 아이디(이슈 #2294 판 B 2.4) — `done_by` 는 PC 마다 다른 번호다.
    "human_todo": (
        ("done_login", "TEXT NOT NULL DEFAULT ''"),
    ),
    # 질문 카드 답(이슈 #2112)과 훅 맥박·늦은 답 까닭(이슈 #20020) — CREATE TABLE 끝과 같은 차례. 옛 행은 빈 답·권한 요청(0)·맥박 없음이다.
    "perm_ask": (
        ("answers", "TEXT NOT NULL DEFAULT ''"),
        ("can_answer", "INTEGER NOT NULL DEFAULT 0"),
        ("seen_at", "TEXT"),
        ("late_why", "TEXT NOT NULL DEFAULT ''"),
    ),
    # 합칠 때 원본에 서 있던 장부 없는 예약(이슈 #20018)과 닫히며 떨어질 태그(이슈 #20058, `WAIT_TAGS_DROPPED_ON_DONE`) — 원본이
    # 닫히며 비므로 롤백이 여기서 되살린다. 옛 행은 빈 값(되살릴 것 없음)이다.
    "issue_merge_src": (
        ("resv_at", "TEXT NOT NULL DEFAULT ''"),
        ("resv_cond", "TEXT NOT NULL DEFAULT ''"),
        ("resv_woke", "TEXT NOT NULL DEFAULT ''"),
        ("dropped_tags", "TEXT NOT NULL DEFAULT ''"),
        # 다시 챙길 날(이슈 #20147) — 닫는 전이가 세 칸을 비우므로 롤백이 여기서 되살린다. wait_until 은 그때의 `archived_until`
        # 이되 다시 챙길 날일 때만 적는다(그냥 보관 날짜는 닫혀도 남아 박제할 것이 없다).
        ("wait_until", "TEXT NOT NULL DEFAULT ''"),
        ("wait_since", "TEXT NOT NULL DEFAULT ''"),
        ("wait_note", "TEXT NOT NULL DEFAULT ''"),
    ),
    "issue_dep": (
        # AI 제안 의존(이슈 #703) — 1 이면 아직 사람이 승인 안 한 제안이다.
        # 칩 계산(triage_chip)은 proposed=0 만 본다: 제안이 승인 전에 자동
        # 발사를 멎게 하면 안 된다.
        ("proposed", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "notification": (
        # 발송 실패 사유(이슈 #1108, 결정 1103.11) — 게이트를 지났는데(gate='')
        # 발송이 실패한 행(sent=0)에 첫 사유 한 줄을 남긴다. 화면 머리 경고 띠가
        # 이 값을 보인다. 게이트에 막힌 행과 보낸 행은 빈 값이다 — 옛 행도 빈
        # 값이고 소급하지 않는다(앞으로만). 웹훅 주소 같은 비밀값은 담지 않는다.
        ("send_error", "TEXT NOT NULL DEFAULT ''"),
        # 받는 사람(팀 콘솔 P3, 이슈 #1157). NULL = 모두.
        ("user_id", "INTEGER"),
        # 폰 알림판에서 거둔 때(이슈 #2354, `retract.sweep`). NULL = 아직 안 거뒀다. 옛 행은 소급하지 않는다 — 표지
        # (`sequence_id`) 없이 나간 행은 가리킬 수 없어, 쓸기는 설정 `notify.clear_from_id` 뒤 행만 본다.
        ("cleared_at", "TEXT"),
        # 해소 판정 근거(이슈 #2355) — 발송 때 `notify.emit*` 의 `refs` 가 JSON 객체 글로 적는다(비면 '').
        # `{"decisions": [...]}`(묶음 결정 알림)·`{"merge_request": id}`(머지 워커 알림). 옛 행은 빈 값 — 판정 없음.
        ("refs", "TEXT NOT NULL DEFAULT ''"),
        # 소리를 내며 갔나(이슈 #20791). 옛 행은 0 — 모르면 안 울린 것으로 친다.
        ("rang", "INTEGER NOT NULL DEFAULT 0"),
    ),
}


def _stale_views(conn, want):
    """`want`(창 이름 → 정의 글) 가운데 DB 에 저장된 글이 다르거나 없는 이름들 — sqlite 는 `CREATE VIEW` 문장을 쓴 글자 그대로
    둔다(`IF NOT EXISTS` 만 뺀다)."""
    have = dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type='view'").fetchall())
    return [name for name, sql in want.items() if have.get(name) != sql]


def _add_launch_mode(conn):
    """`issue.launch_mode` 칸을 더하고, 이미 쓰던 관제소면 `launch.mode=do` 를 적는다(이슈 #20611) — 한 거래다.

    공장값이 「머지 전 확인」이라, 세션을 띄운 적이 있는데 방향을 고른 적이 없는 관제소에는 쓰던 동작을 적어 둔다. 칸이 「이미 했다」의
    표시라 따로 커밋하면, 그 사이에 잠금으로 진 접속이 다시 돌 때 칸만 보고 지나가 값이 영영 안 적힌다. 잠금 안에서 칸을 다시 재므로
    늦은 접속은 아무것도 안 하고, 뒤에 사람이 지운 값도 되살리지 않는다. `issue_session` 은 행이 있나만 본다 — 옛 DB 에서는 그 표의
    칸이 아직 덜 붙었다."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if "launch_mode" not in {r["name"] for r in conn.execute("PRAGMA table_info(issue)")}:
            conn.execute(f"ALTER TABLE issue ADD COLUMN launch_mode {dict(_MIGRATE_COLS['issue'])['launch_mode']}")
            if conn.execute("SELECT 1 FROM issue_session LIMIT 1").fetchone():
                conn.execute("INSERT OR IGNORE INTO setting(key, value, updated) VALUES('launch.mode', 'do', ?)", (_now(),))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _migrate(conn):
    # 이슈 화면이 보는 창(이슈 #354). 이슈가 아닌 행(`HIDDEN_KINDS`)만 가린다 — 화이트리스트
    # (`kind='normal'`)로 쓰면 urgent·dated·unblock 이슈가 조용히 사라진다.
    # `SELECT *` 라서 ALTER 로 컬럼이 늘어도 뷰가 따라온다(재생성 불필요, 실측).
    # SCHEMA(정적 DDL 문자열)가 아니라 여기 두는 이유 — `_migrate` 는 이미
    # 표 자체를 보는 자리로 그물(`test_no_new_raw_list_queries`)이 허용하는데,
    # 뷰의 정의 자체는 원리상 `issue_task` 를 볼 수 없다(자기 참조 순환) —
    # `FROM issue` 를 안 쓰는 뷰 정의는 존재하지 않는다. SCHEMA 안에 두면
    # 이 한 줄이 그물의 "(module)" owner 로 잡혀, 그물을 어기지 않고는
    # 뷰를 정의할 방법이 없어진다.
    # **보관(archived_until)은 여기서 안 가린다**(이슈 #712) — 뷰에서 가리면
    # `open_blockers_map`·중복 검사까지 눈이 멀어, 보관한 선행에 걸린 후행이
    # ⛔ 에서 🟢 로 뒤집혀 자동 발사되고 같은 제목의 이슈가 새로 생긴다.
    # 가리는 일은 목록·큐 호출 지점이 한 줄씩 명시적으로 한다.
    # **저장된 정의가 이 글과 다를 때만** 지우고 다시 만든다(이슈 #20544) — `CREATE VIEW IF NOT EXISTS` 는 있는 창을 안 바꿔
    # 옛 정의가 남는다. 여러 프로세스에서 되풀이해 도는 자리라 보통 길은 읽기 한 번이고 쓰기 잠금을 안 잡는다. 바꿀 때는
    # 잠금 안에서 다시 재서 늦은 쪽이 아무것도 안 한다. 옛 빌드로 되돌려도 그쪽은 있는 창을 그대로 쓴다.
    # 둘째 창 `issue_live` 는 조각만 뺀다(이슈 #20544) — 세션에서 번호를 찾거나, 기다리던 것을 깨우거나, 알리고 세는 길이 읽는다.
    # 그런 길이 `issue_task` 를 읽으면 가린 일반 대화가 끊긴다. 화면 목록이 이것을 읽으면 대화가 샌다 — 읽어도 되는 함수의
    # 목록은 `tests/test_inbox_leak.py::test_live_view_readers_are_listed` 다.
    want = {name: f"CREATE VIEW {name} AS SELECT * FROM issue WHERE kind NOT IN ({', '.join(repr(k) for k in hide)})"
            for name, hide in (("issue_task", HIDDEN_KINDS), ("issue_live", ("idea",)))}
    if _stale_views(conn, want):
        conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            for name in _stale_views(conn, want):
                conn.execute(f"DROP VIEW IF EXISTS {name}")
                conn.execute(want[name])
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    added_asker = False
    for table, cols in _MIGRATE_COLS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, ddl in cols:
            if col not in have:
                if (table, col) == ("issue", "launch_mode"):
                    _add_launch_mode(conn)
                    continue
                try:
                    conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                except sqlite3.OperationalError as e:
                    # PRAGMA(읽기) ↔ ALTER(쓰기) 사이가 원자적이지 않다 — 새
                    # 컬럼을 더한 코드를 배포한 직후, 두 접속이 같은 순간에
                    # 들어오면 뒤늦은 쪽의 ALTER 가 `duplicate column name` 으로
                    # 죽어 **접속 자체가** 실패한다(1회성: 컬럼은 이미 생겼다).
                    # 남이 방금 더해 둔 것은 우리가 원한 결과라 그대로 넘어간다.
                    # 다른 OperationalError(`database is locked` 등)는 삼키지
                    # 않는다 — 그건 재시도해야 하는 사실이고, 여기서 숨기면
                    # 스키마가 반만 올라간 DB 를 정상으로 취급하게 된다.
                    if "duplicate column" not in str(e).lower():
                        raise
                else:
                    if (table, col) == ("issue", "pin_rank"):
                        _backfill_pin_rank(conn)
                    elif (table, col) == ("issue", "asker"):
                        added_asker = True
                    elif (table, col) == ("issue_call_line", "own"):
                        # 옛 기록은 맡긴 말을 글로 견주어 알아봤다 — 다시 보낼 때 같은 말이 두 번 실리지 않게 표시를 옮긴다
                        conn.execute("UPDATE issue_call_line SET own=1 WHERE who='me' AND hand IN ('sent','failed') AND mid<>''")
                        conn.commit()
    # 누가 바랐나 옛 행 채우기(이슈 #20259) — 고리가 다 돈 뒤에 부른다: `issue` 가 `issue_session` 보다 앞이라 고리 안에서 부르면
    # 옛 DB 에서 `issue_session.bg_id` 같은 칸이 아직 없을 수 있다. 칸을 더한 접속만 부른다(경합으로 남이 먼저 더했으면 그쪽이 채웠다).
    if added_asker:
        fill_asker(conn)
    # 요건 묶음 조회(이슈 #1556) — req_id 가 ALTER 로 붙는 칸이라 SCHEMA 가 아니라 여기서 세운다
    # (SCHEMA 에 두면 옛 DB 를 여는 첫 순간 `no such column` 으로 접속이 죽는다, 아래 _IDX_ATTACHED 와 같은 이유).
    conn.execute("CREATE INDEX IF NOT EXISTS idx_issue_req ON issue(req_id)")
    # 사슬 걷기(`chain_of`·`track_of`)의 자식 찾기 `WHERE parent_id=?` — 색인이 없으면 이슈마다 표를 통째로 훑어 차례별 보기
    # 한 장이 0.7초를 여기서 썼다(이슈 #20027). parent_id 도 ALTER 로 붙은 칸이라 위와 같은 까닭으로 여기서 세운다
    conn.execute("CREATE INDEX IF NOT EXISTS idx_issue_parent ON issue(parent_id)")
    # 처음 쪽 이슈에서 이어 생긴 것 찾기 `WHERE from_id=?`(이슈 #20134 판 2) — from_id 도 ALTER 로 붙은 칸이라 위와 같은 까닭으로 여기서 세운다
    conn.execute("CREATE INDEX IF NOT EXISTS idx_issue_from ON issue(from_id)")
    # 세션이 만든 이슈 찾기 `WHERE src_session IN (…)`(`requirement.candidates`, 이슈 #20673) — 후손마다 물어, 세션을 많이 띄운 이슈의 상세를
    # 짓는 시간의 35%가 표를 훑는 데 들었다. src_session 도 ALTER 로 붙은 칸이다
    conn.execute("CREATE INDEX IF NOT EXISTS idx_issue_src_session ON issue(src_session)")
    # 세션의 이슈 찾기 `WHERE bg_id=?`(`issues_of_session`) — 세션 목록이 행마다 부른다(이슈 #20676). bg_id 도 ALTER 로 붙은 칸이다
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sess_bg ON issue_session(bg_id)")
    # `claude_sid IN (…) OR bg_id IN (…)` — 상태 표시줄이 산 세션의 이슈를 5초마다 찾는다(이슈 #20676). 한쪽만 색인이 있으면 표를 다 훑는다
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sess_sid ON issue_session(claude_sid)")
    # 같은 맡기기는 한 행(이슈 #20111 판 3) — 두 번 누름·끊긴 뒤 다시 보냄이 같은 `once` 로 오면 둘째 INSERT 가 걸린다. once 가 ALTER
    # 로 붙는 칸이라 위와 같은 까닭으로 여기서 세운다. 빈 값(열쇠 없는 보통 글)은 묶지 않는다
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_session_chat_once ON issue_session_chat(issue_id, once)"
                 " WHERE once <> ''")
    # 처리가 빠진 사람 말 찾기(`said._unmarked`, 이슈 #20836) — 「세션이 정한 것」 화면과 저녁 알림이 모든 이슈에서 그 시각 뒤의 글, 글로 적은 답,
    # 옮긴 기록만 읽는다. 색인이 없으면 세 표를 통째로 훑는다. src_mid 가 ALTER 로 붙는 칸이라 여기서 세운다
    conn.execute("CREATE INDEX IF NOT EXISTS idx_session_chat_created ON issue_session_chat(created)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_decision_typed ON issue_decision(answered_at) WHERE answered_by='user'")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_log_src_mid ON issue_log(at) WHERE src_mid<>''")
    # **붙인** (이슈, 세션) 쌍은 하나다(이슈 #378, 독립 리뷰 Important 7).
    # `attach_session` 의 멱등 계약이 SELECT→INSERT 라 그 사이가 원자적이지
    # 않은데, 콘솔은 ThreadingHTTPServer(console.py:3512)이고 커밋 훅은
    # 붙이기를 백그라운드로 던진다 — 커밋 둘이 겹치면 실제로 경합한다.
    # 실측(수리 전, 6스레드×12회): 4회가 같은 쌍을 2~4행 만들었고, 행이 늘면
    # 그 세션의 **회차가 커밋 수만큼 생긴다**. 응용 코드의 검사로는 못 막으니
    # 제약을 표에 둔다.
    # SCHEMA(정적 DDL)가 아니라 여기 두는 이유는 뷰와 같다 — 조건에 쓰는 두
    # 칸이 위 ALTER 로 붙는 칸이라, SCHEMA 에 두면 옛 DB 를 여는 첫 순간
    # `no such column: bg_id` 로 **접속 자체가** 죽는다(실측).
    # 범위를 좁힌 두 조건:
    #   `bg_id<>''` — tmux 시절 옛 행이 빈 값이고 실행 키가 아니라 같은 이슈에
    #     여럿 있을 수 있다(라이브 실측 2026-09-07: 150행 중 8행).
    #   `origin<>'launch'` — 발사분은 이 결함의 경로가 아니다(`add_session` 은
    #     발사마다 한 번, 단일 writer 다). 발사분까지 묶으면 id8 재사용이라는
    #     드문 사건이 **발사 기록 실패**로 바뀐다 — 붙이기 입구를 고치다 발사
    #     경로에 새 크래시를 만드는 셈이라, 이 판의 결함만 정확히 덮는다.
    _IDX_ATTACHED = ("CREATE UNIQUE INDEX IF NOT EXISTS idx_sess_attached_bg"
                     " ON issue_session(issue_id, bg_id)"
                     " WHERE bg_id <> '' AND origin <> 'launch'")
    try:
        conn.execute(_IDX_ATTACHED)
    except sqlite3.IntegrityError:
        # **이 인덱스만은 위반 행을 전제한다** — 존재 이유가 "이전 판 코드가
        # 중복을 만들었다"이기 때문이다(독립 리뷰 Important 7 실측: 6스레드
        # 12시행 중 4시행이 2~4행). 무방비로 두면 그런 DB 는 `connect()` 가
        # 여기서 죽어 **콘솔·CLI·데몬이 전부 영구히 못 뜬다**(재리뷰
        # Important 1, 재현 완료). 제품 도구로는 복구가 안 되는 자리다.
        # 접는 방향은 `attach_session` 머리말의 멱등 계약 그대로 —
        # **먼저 붙은 것이 이긴다**(가장 작은 id 를 남긴다).
        # 위 ALTER 블록의 `duplicate column` 가드와 같은 관용구다: 남이/옛
        # 코드가 만들어 둔 상태를 우리가 원한 결과로 접되, 다른 오류는 안 삼킨다.
        conn.execute(
            "DELETE FROM issue_session WHERE bg_id <> '' AND origin <> 'launch'"
            " AND id NOT IN (SELECT MIN(id) FROM issue_session"
            " WHERE bg_id <> '' AND origin <> 'launch' GROUP BY issue_id, bg_id)")
        conn.execute(_IDX_ATTACHED)
        # **커밋이 이 분기의 절반이다**(최종 리뷰 Important 1). 위 DELETE 가
        # 암묵 트랜잭션을 열고 CREATE 가 그 안에서 도는데, `_migrate` 도
        # `connect()` 도 여기선 커밋하지 않아 `close()` 가 통째로 롤백했다 —
        # 중복이 있는 DB 에서는 **인덱스가 영영 안 서고**(실측: 같은 conn 에선
        # 행 1·인덱스 1, close 뒤엔 행 3·인덱스 0) 파괴적인 DELETE 가 남의
        # 커밋에 얹혀 나갈 때까지 떠 있었다. 아래 project_id 이관 블록이 같은
        # 이유로 커밋하는 것과 같은 모양이다.
        conn.commit()
    # 1차판의 단일 연결(issue.project_id) → 다중(join) 이관. 복사 후 원본을
    # NULL 로 지워야 멱등이 된다 — 남겨 두면 사용자가 join 에서 연결을 풀어도
    # 다음 접속의 재복사가 연결을 부활시킨다. 이후 project_id 컬럼은 죽은
    # 컬럼(읽기·쓰기 모두 없음, SQLite ALTER DROP 회피).
    # 읽기 가드가 필수다(2차 리뷰 I1) — 없으면 이 두 문장이 **매 connect 를
    # writer 로** 만들어, 다른 쓰기 트랜잭션과 부딪히면 접속 자체가
    # `database is locked` 로 죽는다(정착 상태의 connect 는 읽기 전용이어야 한다).
    if conn.execute("SELECT 1 FROM issue WHERE project_id IS NOT NULL"
                    " LIMIT 1").fetchone() is not None:
        conn.execute(
            "INSERT OR IGNORE INTO issue_project(issue_id, project_id)"
            " SELECT id, project_id FROM issue WHERE project_id IS NOT NULL")
        conn.execute("UPDATE issue SET project_id=NULL"
                     " WHERE project_id IS NOT NULL")
        conn.commit()
    # 합류한 콘솔의 옛 `team_pending` 에 `confirmed` 칸(이슈 #20080) — 합류(`teamschema.ensure_tables`)는 다시 돌지 않아
    # 여기서 더한다. 안 더하면 동기화 바퀴의 `teampromote.auto_pending` 이 `no such column` 으로 매번 죽어 받기까지 건너뛴다.
    teamschema.ensure_confirmed(conn)
    teamschema.ensure_tjob(conn)        # 팀 작업 사본 표(이슈 #20223 판 3) — 같은 까닭
    teamschema.ensure_ask(conn)         # 팀원 요청 사본 표(이슈 #20494 판 2) — 같은 까닭
    # 사람 말의 처리를 이때부터 센다(이슈 #20836, `said.SINCE`) — 옛 말까지 세면 배포한 날 모든 세션이 되돌려지고 닫기가 막힌다. 읽고 나서
    # 쓴다: 정착한 DB 의 접속은 읽기 전용이어야 한다
    if conn.execute("SELECT 1 FROM setting WHERE key='said.since'").fetchone() is None:
        conn.execute("INSERT OR IGNORE INTO setting(key, value, updated) VALUES('said.since', ?, ?)", (_now(), _now()))
        conn.commit()
    # 답을 본 표의 기준선(이슈 #20883) — 배포 앞의 글까지 안 본 답이면 옛 이슈마다 짝이 선다. 새 DB 는 글이 없어 0 이다
    if conn.execute("SELECT 1 FROM pair_seen WHERE mid=''").fetchone() is None:
        conn.execute("INSERT OR IGNORE INTO pair_seen(mid, person, key, issue_id, at)"
                     " SELECT '', 0, CAST(COALESCE(MAX(id), 0) AS TEXT), 0, ? FROM issue_session_chat", (_now(),))
        conn.commit()


# 정렬: 완료는 뒤로 → 손으로 정한 순번(rank, 없으면 뒤로) → 높은 우선순위 →
# 마감 임박 → 최신. rank 를 맨 앞(완료 다음)에 두는 게 계약이다 — "내가 옮긴
# 순서"가 우선순위·마감 자동 정렬을 이긴다(2026-08-14 사용자 결정). 순번 없는
# 이슈는 rank 블록 **아래**에 종전 정렬로 온다 — 단 **새 등록은 create() 가
# 최상위 rank(MIN-1)를 바로 부여**해 맨 위에 선다(이슈 #189 4항, 2026-08-14
# 계약의 "새 등록 포함" 단서를 대체 — 새로 담은 것이 화면 밖으로 사라졌다).
_ORDER = (" ORDER BY (state='done') ASC,"
          " (rank IS NULL) ASC, rank ASC,"
          " CASE prio WHEN 'high' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END,"
          " (due IS NULL) ASC, due ASC, id DESC")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def today_str():
    return time.strftime("%Y-%m-%d")


def _arch_clause():
    """`archive_visible` 의 **절 문자열만** — 파라미터를 호출자가 직접
    끼우는 자리용(문자열 가운데에 절을 넣어야 해 튜플이 거추장스러운 곳).

    **날짜 인자를 받지 않는다.** 절 문자열은 날짜와 무관한데 인자를 두면
    이름이 "날짜를 받는다"고 말하게 되고, 다음 사람이 `_arch_clause(d)` 를
    쓰고 정작 바인딩을 잊는 함정이 된다(재리뷰 Minor)."""
    return archive_visible()[0]


def archive_visible(day=None):
    """(SQL 조각, 파라미터) — 보관 중인 행을 가리는 **공통 절**(이슈 #712).

    `WHERE` 가 이미 선 SQL 뒤에 그대로 이어 붙이고, 파라미터를 같은 자리에
    끼운다. 절을 한 곳에 두는 이유는 경계 때문이다 — `<=` 인지 `<` 인지가
    자리마다 갈리면 "돌아오는 날"이 화면마다 하루씩 어긋난다.

    **`date('now')` 를 SQL 에 쓰지 않는다.** 오늘을 파이썬에서 받아 바인딩
    하는 것이 계약이다 — SQL 안에서 시계를 읽으면 가짜-오늘로 달력을 미는
    테스트가 이 절만 못 민다. 호출자는 이미 가진 `day` 를 넘기고,
    없으면 `today_str()` 이 기본값이다."""
    return (" AND (archived_until IS NULL OR archived_until<=?)",
            day or today_str())


def norm_tags(raw):
    """'a, b ,,c' → 'a,b,c'. 빈 조각·공백을 없애야 태그 필터가 정확해진다.

    **중복도 없앤다**(먼저 나온 자리를 남기는 순서 보존). 이어달리기(이슈
    #487)가 같은 이슈에 회차를 쌓으면서 생긴 자리다 — `_handoff_continue`
    는 `--wait-push` 마다 기존 태그열에 `wait:push` 를 이어붙이는데, 새
    번호를 따던 종전 갈래는 매번 새 이슈라 중복이 안 났다. 같은 이슈에
    두 번 걸면 `관제소,wait:push,wait:push` 가 저장된다(2026-09-10 라이브
    실측). 태그가 값이 아니라 집합이라 중복은 어느 경로에서도 뜻이 없고,
    필터 카운트만 부풀린다 — 호출자마다 막지 말고 여기서 한 번 막는다."""
    parts = [p.strip() for p in (raw or "").split(",")]
    seen = {}
    for p in parts:
        if p:
            seen.setdefault(p, None)
    return ",".join(seen)


def _show_by_pc(conn):
    """`show` 의 유일함을 `target` 에서 `(pc, target)` 으로 바꾼다(이슈 #20676) — 홈 자리가 같아 두 PC 의 같은 경로와 포트가 다른 것이다. SQLite 는
    있는 표의 유일함을 못 바꿔 새로 지어 옮긴다. 한 트랜잭션이라 도중에 죽으면 옛 표 그대로이고, 함께 연 접속은 잠금 안에서 다시 본다."""
    def old():
        cols = conn.execute("SELECT group_concat(c.name) FROM pragma_index_list('show') i, pragma_index_info(i.name) c"
                            " WHERE i.\"unique\" GROUP BY i.name").fetchall()
        return any(r[0] == "target" for r in cols)
    if not old():
        return
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if old():
            made = re.search(r"CREATE TABLE IF NOT EXISTS show (\(.*?\));", SCHEMA, re.S)[1]
            names = ", ".join(r["name"] for r in conn.execute("PRAGMA table_info(show)"))
            conn.execute(f"CREATE TABLE show_by_pc {made}")
            conn.execute(f"INSERT INTO show_by_pc({names}) SELECT {names} FROM show ORDER BY rowid")
            conn.execute("DROP TABLE show")
            conn.execute("ALTER TABLE show_by_pc RENAME TO show")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


LOCAL_EXECUTOR = work.LOCAL_EXECUTOR    # 개인 사람에 묶이는 씨앗 실행기의 id


def _seed_people(conn):
    """사람 행이 하나도 없는 DB 에 씨앗 셋을 넣는다: 개인 사람·클로드·로컬 실행기(토큰 없음).

    팀 서버(`bin/watchdog-server init`)는 씨앗 뒤 개인 사람을 따로 끈다. 씨앗이 끝난 DB 의 connect 는 읽기 전용이다(읽기 가드)
    — 쓰기 트랜잭션을 쥔 쪽과 부딪혀 접속이 죽으면 안 된다. 두 접속이 동시에 처음 들어오면
    `BEGIN IMMEDIATE` 안의 재확인이 한쪽만 통과시킨다."""
    if conn.execute("SELECT 1 FROM user WHERE kind='person' LIMIT 1").fetchone() is not None:
        return
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM user WHERE kind='person' LIMIT 1").fetchone() is None:
            now = _now()
            cur = conn.execute(
                "INSERT INTO user(kind, name, role, disabled, created)"
                " VALUES ('person', '나', 'admin', 0, ?)", (now,))
            conn.execute(
                "INSERT INTO user(kind, name, role, created) VALUES ('claude', '클로드', 'member', ?)",
                (now,))
            conn.execute(
                "INSERT INTO executor(id, user_id, name, created) VALUES (?, ?, ?, ?)",
                (LOCAL_EXECUTOR, cur.lastrowid, LOCAL_EXECUTOR, now))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


NOTIFICATION_READ_MARKER = "notification_read.migrated"


def _migrate_notification_read(conn):
    """읽음 기록을 `notification.read_at` 칸에서 `notification_read` 표로 옮긴다 — 한 번짜리(팀 콘솔 P3, #1157).

    `read_at IS NOT NULL` 인 행을 개인 사람의 읽음 행으로 적는다. 안 읽음 셈은 이제 `notification_read` 만
    보므로 이걸 안 하면 이미 읽은 알림이 전부 안 읽음으로 돌아온다. **`read_at` 칸은 지우지도 쓰지도 않는다**
    — 옛 코드로 되돌려도 옮기기 전 상태가 그대로 보인다. 표식(`setting`)이 서면 읽기 한 번으로 끝난다.
    `INSERT OR IGNORE` 라 두 접속이 함께 들어와도, 도중에 죽어도 다시 돌려 안전하다."""
    if setting_get(conn, NOTIFICATION_READ_MARKER, "") == "1":
        return
    me = conn.execute("SELECT id FROM user WHERE kind='person' ORDER BY id LIMIT 1").fetchone()
    if me is not None:
        conn.execute(
            "INSERT OR IGNORE INTO notification_read(notification_id, user_id, at)"
            " SELECT id, ?, read_at FROM notification WHERE read_at IS NOT NULL", (me["id"],))
        conn.commit()
    setting_set(conn, NOTIFICATION_READ_MARKER, "1")


# 다른 writer 가 트랜잭션을 쥐고 있을 때 기다리는 시간. 사람이 폰에서 저장 버튼을
# 누르고 기다리는 화면이라 너무 길면 응답이 멈춘 것처럼 보이고, 너무 짧으면 Claude
# 세션의 짧은 쓰기 한 번에도 저장이 실패한다.
BUSY_TIMEOUT_SEC = 15


def _prepare(conn):
    """WAL 과 스키마를 깐다. 여러 프로세스와 접속이 되풀이해 돌리는 것이라 모든 줄이 다시 돌려도 같다."""
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    _show_by_pc(conn)
    conn.executescript(JOURNAL_SCHEMA)
    _seed_people(conn)
    _migrate_notification_read(conn)
    for _plugin, sql in PLUGIN_SCHEMA:      # 플러그인 표(④) — 핵심 뷰·이관 칸 뒤에 돈다
        conn.executescript(sql)


# 이 프로세스가 점검을 마친 DB(이슈 #20668) — (장치, inode) → (`_schema_print()`, `PRAGMA schema_version`). 화면 하나가 DB 를 스무 번
# 넘게 열어, 열 때마다 스키마 문장 180개를 다시 돌리면 뒤쪽 일이 도는 동안 줄 서기가 화면 시간의 절반을 넘었다. 같은 파일이고 둘 다
# 그대로일 때만 `_prepare` 를 건너뛴다. 다른 프로세스가 표나 칸을 바꾸거나 플러그인 표가 늦게 실리면 값이 달라져 다시 돈다.
_PREPARED = {}
_PREPARED_LOCK = threading.Lock()    # 콘솔은 요청마다 스레드다 — GIL 이 없는 파이썬에서도 서게 잠근다


def _schema_print():
    """`_prepare` 가 까는 것의 지문. 글자를 해시하지 않고 묶음째 견준다 — 같은 객체면 견주기가 곧바로 끝난다."""
    return SCHEMA, JOURNAL_SCHEMA, HIDDEN_KINDS, tuple(_MIGRATE_COLS.items()), tuple(PLUGIN_SCHEMA)


def _schema_version(conn):
    """SQLite 가 표·칸·창·색인·트리거가 바뀔 때마다 올리는 번호."""
    return conn.execute("PRAGMA schema_version").fetchone()[0]


def _file_key(p):
    """DB 파일의 (장치, inode). 파일이 없는 DB(`:memory:`, 이름 없는 임시 DB)는 None — 연결마다 새 DB 라 늘 점검한다."""
    if not p or p == ":memory:":
        return None
    try:
        st = os.stat(p)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def _ensure_prepared(conn, p, key=None):
    """이 프로세스가 같은 파일을 이미 점검했으면 번호만 읽고, 아니면 `_prepare` 를 돌린다. `key` 는 문이 말해 준 파일 번호다."""
    key, want = key or _file_key(p), _schema_print()
    before = _schema_version(conn)
    if key is not None:
        with _PREPARED_LOCK:
            if _PREPARED.get(key) == (want, before):
                return
    _prepare(conn)
    # 점검하는 사이에 번호가 움직였으면(우리가 표를 지었거나 남이 바꿨거나) 적지 않는다 — 다음 접속이 한 번 더 점검하고 적는다.
    if key is not None and _schema_version(conn) == before:
        with _PREPARED_LOCK:
            _PREPARED[key] = (want, before)


def connect(path=None, factory=None):
    """스키마 자동 생성 + WAL. 호출자가 close 한다. 점검은 프로세스에서 DB 파일마다 한 번이다(`_ensure_prepared`).

    `factory` 는 `sqlite3.connect` 의 연결 클래스다(없으면 기본). 팀 서버가 커밋을 미루는 하위 클래스로 연다
    (이슈 #2294 판 B 3.3).

    관제소가 다른 PC 에 있으면 파일 대신 DB 문으로 연다(`dbdoor.side`, 이슈 #20676). 부르는 쪽은 그대로다."""
    p = path or DB_PATH
    wdhome.refuse_live_in_test(p, "트래커 DB")   # 루트 conftest 없이 돈 시험이 운영 DB 에 쓰지 않게(이슈 #20411)
    if p == DB_PATH and not wdhome.in_pytest():
        dbguard.guard(p)            # 이 프로세스가 DB 파일을 sqlite 밖에서 열면 잠금이 풀려 DB 가 깨진다(이슈 #1837)
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    # `timeout=` 이 곧 busy_timeout 이다(실측: connect(timeout=15) → PRAGMA
    # busy_timeout 15000). 따로 PRAGMA 를 걸면 중복이라 지워도 아무도 모른다 —
    # 값을 바꾸려면 BUSY_TIMEOUT_SEC 하나만 고치면 된다.
    key = None
    if factory is None and dbdoor.side(p) == "door":
        conn = dbdoor.connect(p, busy=BUSY_TIMEOUT_SEC)
        conn.row_factory = sqlite3.Row
        if conn.prepared:           # 문이 같은 표 정의로 이미 점검했다
            return conn
        key = conn.file_key
    else:
        kw = {"factory": factory} if factory is not None else {}
        conn = sqlite3.connect(p, timeout=BUSY_TIMEOUT_SEC, **kw)
        conn.row_factory = sqlite3.Row
    # 새 DB 를 둘이 함께 열면 늦은 쪽이 busy_timeout 을 기다리지 못하고 곧바로 진다(이슈 #20493): WAL 전환은 `database is
    # locked`, 상대가 표를 짓는 사이의 문장은 `database schema has changed`. 그 둘만 같은 시한 안에서 처음부터 다시 한다.
    until = time.monotonic() + BUSY_TIMEOUT_SEC
    while True:
        try:
            _ensure_prepared(conn, p, key)
            return conn
        except sqlite3.OperationalError as e:
            conn.rollback()
            if not ("locked" in str(e) or "schema has changed" in str(e)) or time.monotonic() >= until:
                conn.close()
                dbguard.alarm(e)        # DB 깨짐이면 콘솔이 바로 알린다(이슈 #1837) — 다른 프로세스와 보통 오류는 지나간다
                raise
            time.sleep(0.01)
        except sqlite3.DatabaseError as e:
            conn.close()
            dbguard.alarm(e)
            raise


def connect_plain(path=None):
    """쓰기까지 하는 연결이되 표를 만들거나 고치지 않는다(`_prepare` 를 안 지난다). 없는 DB 는 `sqlite3.OperationalError` 다.

    배포 전의 코드로 도는 것(`main-check` 와 그것이 부른 시험 줄)이 쓴다 — `connect` 로 열면 아직 재지 않은 스키마가 운영 DB 에 깔린다."""
    p = path or DB_PATH
    wdhome.refuse_live_in_test(p, "트래커 DB")
    if p == DB_PATH and not wdhome.in_pytest():
        dbguard.guard(p)
    if dbdoor.side(p) == "door":
        conn = dbdoor.connect(p, busy=BUSY_TIMEOUT_SEC)
    else:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(os.path.abspath(p))}?mode=rw", uri=True, timeout=BUSY_TIMEOUT_SEC)
    conn.row_factory = sqlite3.Row
    return conn


def connect_ro(path=None, busy=None):
    """읽기만 하는 연결. 표를 만들거나 고치지 않고, 없는 DB 는 `sqlite3.OperationalError` 다. 파일이냐 문이냐는 `connect` 와 같다.

    `busy` 는 잠긴 DB 를 기다리는 초다(없으면 `BUSY_TIMEOUT_SEC`) — 오래 서 있으면 안 되는 읽기가 짧게 준다. 주면 닫힌 문도 그만큼만
    두드린다(없으면 `dbdoor.DIAL_SEC`)."""
    p = path or DB_PATH
    wait = BUSY_TIMEOUT_SEC if busy is None else busy
    wdhome.refuse_live_in_test(p, "트래커 DB")
    if p == DB_PATH and not wdhome.in_pytest():
        dbguard.guard(p)
    if dbdoor.side(p) == "door":
        conn = dbdoor.connect(p, ro=True, busy=wait, dial=busy)
    else:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(os.path.abspath(p))}?mode=ro", uri=True, timeout=wait)
    conn.row_factory = sqlite3.Row
    return conn


# ------------------------------------------------- 플러그인 표 자리(④, 판 G)
#
# 플러그인이 `reg.schema(sql, on_issue_delete=fn)` 로 제 표를 이 DB 에 둔다. 넣는 것은
# `plugin_registry` 의 검사·넣기 순서(검사 전부 → 넣기 전부)를 따르고, 콘솔 밖 프로세스는
# `load_headless(("schema",))` 로 넣는다. 플러그인을 꺼도 이미 만든 표는 남는다 — 아무도
# DROP 하지 않는다. 훅은 `delete` 가 이슈 행을 지우기 바로 앞에서 등록 순으로 부른다.
PLUGIN_SCHEMA = []          # [(플러그인, sql)] — connect 가 등록 순으로 executescript 한다
ISSUE_DELETE_HOOKS = []     # [(플러그인, fn(conn, iid))]
_CREATE_TABLE_RE = re.compile(
    r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"[\"`\[]?([A-Za-z_][A-Za-z0-9_]*)", re.I)


def _table_names(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _table_counts(conn):
    return {n: conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in _table_names(conn)}


def check_plugin_schema(entries):
    """플러그인 표 묶음 `[(플러그인, sql, on_issue_delete)]` 을 넣지 않고 잰다. 안 되면 ValueError.

    메모리 DB 에 핵심 `SCHEMA`·`_migrate` 와 이미 실린 `PLUGIN_SCHEMA` 를 깐 뒤 묶음의 SQL 을
    차례로 돌린다. SQL 안 `CREATE TABLE` 수만큼 새 표가 생기지 않으면 거절한다 — 핵심이나 먼저
    실린 플러그인 표와 이름이 겹치면 `IF NOT EXISTS` 가 조용히 건너뛰어 남의 표를 제 것으로 안다.
    같은 SQL 을 한 번 더 돌려 던지거나 표·행 수가 바뀌어도 거절한다 — `connect` 가 되풀이해 돈다(프로세스마다 한 번은 꼭)."""
    if not entries:
        return
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row      # `_migrate` 가 행을 이름으로 읽는다
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.executescript(JOURNAL_SCHEMA)  # `connect` 와 같은 순서 — 플러그인 표가 일지 표 이름과 겹치면 여기서 잡는다
        for _plugin, sql in PLUGIN_SCHEMA:
            conn.executescript(sql)
        for plugin, sql, hook in entries:
            if not (isinstance(sql, str) and sql.strip()):
                raise ValueError(f"{plugin}: 표 SQL 이 빈 글이다")
            if hook is not None and not callable(hook):
                raise ValueError(f"{plugin}: 이슈 삭제 훅이 함수가 아니다: {hook!r}")
            names = _CREATE_TABLE_RE.findall(sql)
            before = _table_names(conn)
            try:
                conn.executescript(sql)
            except sqlite3.Error as e:
                raise ValueError(f"{plugin}: 표 SQL 실패 — {e}") from None
            new = _table_names(conn) - before
            if len(new) != len(names):
                clash = sorted(n for n in names if n in before) or names
                raise ValueError(f"{plugin}: 플러그인 표가 이미 있는 표와 겹친다: {clash}")
            # `connect` 는 프로세스마다, 스키마가 바뀔 때마다 이 SQL 을 다시 돈다 — 두 번째 실행이 던지거나(`IF NOT EXISTS` 없는
            # CREATE) 무엇을 바꾸면(맨 INSERT) 플러그인 하나가 모든 프로세스의 connect 를 깬다.
            snap = _table_counts(conn)
            try:
                conn.executescript(sql)
            except sqlite3.Error as e:
                raise ValueError(f"{plugin}: 표 SQL 을 두 번 돌릴 수 없다(IF NOT EXISTS·OR IGNORE 를 써라) — {e}") from None
            if _table_counts(conn) != snap:
                raise ValueError(f"{plugin}: 표 SQL 을 다시 돌리면 표나 행이 바뀐다(IF NOT EXISTS·OR IGNORE 를 써라)")
    finally:
        conn.close()


def add_plugin_schema(entries):
    """검사를 통과한 `[(플러그인, sql, on_issue_delete)]` 를 넣는다."""
    for plugin, sql, hook in entries:
        PLUGIN_SCHEMA.append((plugin, sql))
        if hook is not None:
            ISSUE_DELETE_HOOKS.append((plugin, hook))


# ------------------------------------------------------- 이슈 출처(이슈 #619)
#
# 출처 기록은 **HTTP 층이 아니라 여기**, `create()` 안에 있다. 「디버그」
# #597·#598·#600 은 콘솔·CLI 를 안 거치고 `python3 -c "import tracker …"` 로
# 들어왔다 — 라우트에만 달면 같은 사고가 또 나고, 그때 화면은 또 아무것도
# 못 보여 준다. 목구멍이 하나(`create`)라 여기 한 곳에만 박으면 된다.

_src = threading.local()

# `src_detail` 상한 — 호출 자리 유도값이 `파일:줄 + cwd` 라 경로가 길면 길어진다.
# 사람이 읽는 한 줄이지 로그가 아니므로 행이 무한정 커지게 두지 않는다.
_SRC_DETAIL_MAX = 300

# 「화면 보내기」 창(이슈 #20110)이 만든 이슈의 출처 — 담당자에게 넘긴 팀 이슈와 그 창의 새 이슈가 같이 쓴다. 팀 서버로도 그대로 가서
# (`teamsync.wire_src`) 받는 콘솔이 이 값과 담당으로 받은 요청을 알아본다.
SCREEN_SEND_SRC = ("web", "화면 보내기")
# 담당자에게 넘긴 요청이 묶이는 팀 프로젝트 「관제소」의 키(판단 47) — 팀 서버에 그 키로 있어야 한다. 저장소 풀기(`repos.unpicked_key`)도 이 값을 본다.
SCREEN_SEND_PROJECT = "watchdog"


# 「화면 마킹 보내기」(이슈 #20442)가 만든 이슈의 출처 — 팀원이 화면에 찍은 마크를 담당자에게 보낸 요청이다. 화면 보내기와 같은 길(받은 요청·올라가는 중)을 타고,
# 팀 서버로도 그대로 가서(`teamsync.wire_src`) 받는 콘솔이 알아본다.
MARK_SEND_SRC = ("web", "화면 마킹 보내기")
# 팀 포털에서 가져온 마크를 담당자 콘솔이 이슈로 지은 요청의 출처 머리 — 뒤에 찍은 사람이 붙는다(`("web", PORTAL_MARK_HEAD + <찍은 사람>)`).
PORTAL_MARK_HEAD = "팀 포털 마킹 요청 · "
_SENT_SRCS = (SCREEN_SEND_SRC, MARK_SEND_SRC)
# 「팀원 요청」(이슈 #20494)이 만든 이슈의 출처 — 팀 서버가 요청 이슈를 지을 때 싣는 글이다(서버 쪽 `server/asks.py` 가 쓴다). 콘솔은 이 글로
# 요청을 알아보지 않는다 — 출처 글만 흉내 낸 보통 팀 이슈가 요청 행세를 하기 때문이다(M-4). 알아보는 것은 사본 표 `team_ask` 의 행이다(`is_ask`).
ASK_SRC = ("web", "팀원 요청")


def is_ask(conn, iid):
    """이 이슈는 팀원 요청인가 — 사본 표 `team_ask` 에 행이 있나(`askcopy`). 서버가 일반 쓰기를 409 `use_ask` 로 막는 이슈라, 사람 손
    없이 도는 쓰기(발사 차단·조용시간 깨우기·묵은 이슈 정리)는 이것을 건너뛴다. 표가 없는 DB(합류 안 함·옛 사본)는 거짓. SQL 판은 `ask_clause`."""
    return askcopy.has_table(conn) and conn.execute(
        "SELECT 1 FROM team_ask WHERE issue_id=?", (int(iid),)).fetchone() is not None


def asked_by_me(conn, iid):
    """팀원 요청(`is_ask`)이고 물은 사람(`team_ask.from_login`)이 나(`team.login`)인가 — 내가 물은 요청. 합류 안 한 DB 는 거짓."""
    me = askcopy.me(conn)
    got = askcopy.row(conn, iid) if me else None
    return got is not None and got["from_login"].lower() == me.lower()


def ask_clause(conn, alias):
    """`alias` 행이 팀원 요청인 SQL 조건 — `is_ask` 의 SQL 판. 표가 없는 DB 는 `"0"`(어느 이슈도 요청이 아니다)."""
    if not askcopy.has_table(conn):
        return "0"
    return f"EXISTS (SELECT 1 FROM team_ask ak WHERE ak.issue_id={alias}.id)"


def _col(row, key):
    """dict 이든 `sqlite3.Row` 든 칸 하나 — 없으면 빈 글."""
    try:
        return row[key] or ""
    except (KeyError, IndexError):
        return ""


def sent_src(row):
    """이슈 행의 보낸 요청 갈래 — `screen`(화면 보내기)·`mark`(화면 마킹 보내기)·`portal`(팀 포털 마킹 요청), 아니면 빈 글."""
    src = (_col(row, "src_kind"), _col(row, "src_detail"))
    if src == SCREEN_SEND_SRC:
        return "screen"
    if src == MARK_SEND_SRC:
        return "mark"
    return "portal" if src[0] == "web" and src[1].startswith(PORTAL_MARK_HEAD) else ""


def sender_of(row):
    """받은 요청을 보낸 사람 — 포털 요청은 출처 글에서 읽은 찍은 사람, 그 밖에는 만든 사람(`created_login`)."""
    if sent_src(row) == "portal":
        return row["src_detail"][len(PORTAL_MARK_HEAD):]
    return _col(row, "created_login")


def _sent_src_sql(alias):
    """`alias` 행의 출처가 화면 보내기·화면 마킹 보내기인 SQL 조건 — 값은 이 모듈의 상수다."""
    return "(" + " OR ".join(f"({alias}.src_kind='{k}' AND {alias}.src_detail='{d}')" for k, d in _SENT_SRCS) + ")"


def received_clause(conn, col):
    """받은 요청을 고르는 SQL 조건 — 남이 「화면 보내기」·「화면 마킹 보내기」로 나에게 맡겼거나(만든 사람이 남), 내 콘솔이 팀 포털 마크로 지은 요청
    (출처 글이 `PORTAL_MARK_HEAD` 로 시작)이고 세션이 한 번도 안 붙은 이슈(이슈 #20110 판단 47·48, #20442).
    내가 보낸 것은 받은 것이 아니다(등록한 사람이 비었거나 나다). 상태는 부르는 쪽이 본다. 저절로 이슈를 고르는 일은 이것이 아니라
    `by_hand_clause` 를 뺀다. `col`(이슈 번호 열)은 부르는 쪽 코드의 상수다."""
    head = PORTAL_MARK_HEAD
    got = (f"EXISTS (SELECT 1 FROM issue_task rq WHERE rq.id={col} AND ("
           f"({_sent_src_sql('rq')} AND rq.created_login<>''"
           " AND rq.created_login<>(SELECT value FROM setting WHERE key='team.login') COLLATE NOCASE)"
           f" OR (rq.src_kind='web' AND substr(rq.src_detail, 1, {len(head)})='{head}')))")
    if askcopy.has_table(conn):      # 팀원 요청 — 받는 사람이 나이고 아직 답을 기다리는 것(사본 표 `team_ask`, 출처 글이 아니다)
        got += (f" OR EXISTS (SELECT 1 FROM team_ask ra WHERE ra.issue_id={col} AND ra.state='waiting' AND ra.to_login<>''"
                " AND ra.to_login=(SELECT value FROM setting WHERE key='team.login') COLLATE NOCASE)")
    return f"(({got}) AND NOT EXISTS (SELECT 1 FROM issue_session rs WHERE rs.issue_id={col}) AND {mine_clause(conn, col)})"


def by_hand_clause(conn, col):
    """사람이 눌러야만 시작하는 화면 보내기 요청을 고르는 SQL 조건(이슈 #20110 판단 47) — 받은 요청(`received_clause`)과, 내가 담당자에게
    보냈는데 아직 안 올라간 요청(`team_pending` 에 있고 담당이 남이며 세션이 안 붙었다 — 화면 마킹 보내기 포함)이다. 뒤의 것을 내 콘솔이 저절로 집으면 처리 주체
    「클로드」가 함께 올라가 담당자의 콘솔이 띄운다. 사람이 안 눌러도 이슈를 고르는 일(정리자·분류 제안·판 깨우기)이 이것을 빼고, 사람이
    띄우거나 처리 주체를 정하는 길은 보지 않는다. 「팀원 요청」(`ASK_SRC`)은 만든 사람이 나여도 뺀다 — 답이 돌아온 요청을 정리자가 집지 않게."""
    got = received_clause(conn, col)
    if askcopy.has_table(conn):      # 팀원 요청은 누가 만들었든 뺀다 — 사본 표 `team_ask` 의 행으로 안다(출처 글이 아니다)
        got = f"({got} OR EXISTS (SELECT 1 FROM team_ask aq WHERE aq.issue_id={col}))"
    if _teamsync(conn) is None:              # 합류하지 않은 DB 에는 `team_pending` 표가 없다
        return got
    return (f"({got} OR (EXISTS (SELECT 1 FROM issue_task sq JOIN team_pending sp ON sp.issue_id=sq.id WHERE sq.id={col}"
            f" AND {_sent_src_sql('sq')} AND sq.assignee<>''"
            " AND sq.assignee<>(SELECT value FROM setting WHERE key='team.login') COLLATE NOCASE)"
            f" AND NOT EXISTS (SELECT 1 FROM issue_session ss WHERE ss.issue_id={col})))")


def set_src(kind, detail="", session=None, user=None):
    """이 스레드가 이제부터 만드는 이슈의 출처를 심는다.

    라우트 진입에서 심고 요청이 끝나는 자리에서 `clear_src()` 로 지운다 —
    짝은 `console.do_POST` 가 쥔다(요청 하나가 스레드 하나라 거기가 유일하게
    구조적으로 보장되는 자리다). 여기서 잡히는 것이 **정상 경로**(웹·CLI)고,
    안 잡히면 HTTP 를 안 탔다는 뜻이라 `_src_now()` 의 유도가 돈다.

    session=None 이면 **이미 심긴 세션 id 를 물려받는다** — CLI 가 헤더
    (`X-Watchdog-Session`)로 심어 둔 세션을 라우트 라벨이 덮어 지우면, 화면
    배지가 '그 이슈를 만든 대화'로 못 간다. 지우려면 `session=""` 로 명시해라.
    허용 목록 밖 kind 는 'direct' 로 접는다(빈 값이 행에 들어가는 길을 막는
    세 겹 중 첫 겹 — 나머지 둘은 `_src_value`·`create`).

    `user` 는 이 요청의 **사람**(팀 콘솔 P3, 이슈 #1157)이다 — 새 정수 칸
    (`created_by`·`owner_user`·`answered_user`·`src_user`·`user_id`)이 이 값으로
    찬다. 세션 id 와 같은 규칙으로 None 이면 이미 심긴 사람을 물려받는다(라우트
    라벨 덧쓰기가 사람을 지우면 안 된다). 개인 모드는 사람을 안 심는다 — 새 칸이
    NULL 이어야 「개인 모드의 그 사람」이다."""
    _src.kind = kind if kind in SRC_KINDS else "direct"
    _src.detail = (detail or "")[:_SRC_DETAIL_MAX]
    _src.session = (getattr(_src, "session", "") if session is None
                    else session or "")[:8]
    if user is not None:
        _src.user = user


def clear_src():
    """심은 출처를 지운다 — `set_src` 의 짝(요청 finally). 짝 기록(`set_src_mid`)도 함께 지운다."""
    _src.kind = _src.detail = _src.session = _src.mid = _src.pc = ""
    _src.user = None


def src_carry():
    """이 스레드에 심긴 출처 전부 — 요청의 뒷일을 맡은 스레드가 `src_put` 으로 이어받는다."""
    return dict(vars(_src))


def src_put(src):
    vars(_src).update(src)


def _mid_ok(mid):
    """짝 값이 꼴(`config.SRC_MID_RE`)에 맞으면 그 값, 아니면 빈 값."""
    mid = (mid or "").strip() if isinstance(mid, str) else ""
    return mid if config.SRC_MID_RE.match(mid) else ""


def set_src_mid(mid):
    """이 스레드의 요청이 어느 사람 글 때문인지 심는다(이슈 #20161 판 2) — `console.do_POST` 가 `set_src` 와 같은 자리에서
    `X-Watchdog-Src-Mid` 로 심고 `clear_src` 가 지운다. 꼴 밖이면 빈 값으로 둔다(넘김 자체는 막지 않는다).
    `create`·`add_log` 는 이 값을 스스로 쓰지 않는다 — 핸들러가 `src_mid_now()` 를 골라 명시 인자로 넘긴다(인계 후속의
    부모 기록 줄처럼 같은 요청 안의 다른 쓰기가 짝으로 잡히면 「글 → 간 곳」이 어긋난다)."""
    _src.mid = _mid_ok(mid)


def set_src_pc(told):
    """이 스레드의 요청을 부른 명령이 댄 제 PC(`config.PC_HEADER` 머리)를 심는다(이슈 #20676). 지우는 것은 `clear_src` 다."""
    _src.pc = told or ""


def src_pc_now():
    """지금 이 스레드에 심긴 그 글. 안 댔으면 ''."""
    return getattr(_src, "pc", "") or ""


def src_mid_now():
    """지금 이 스레드에 심긴 짝 값. 안 심겼으면 ''."""
    return getattr(_src, "mid", "") or ""


def src_user_now():
    """지금 이 스레드에 심긴 사람의 `user.id`. 안 심겼으면 None(개인 모드·요청 밖)."""
    return getattr(_src, "user", None)


@contextlib.contextmanager
def src_user_scope(user):
    """블록 동안만 이 스레드의 사람을 `user` 로 둔다 — 요청 없는 스레드(자동 이어발사·`wait:*` 재개)가
    앞 세션의 사람을 이어받아 발사 기록·`work.requested_by` 에 적게 한다. `user` 가 None 이면 아무것도 안
    한다. 나올 때 원래 값으로 되돌린다."""
    if user is None:
        yield
        return
    before = getattr(_src, "user", None)
    _src.user = user
    try:
        yield
    finally:
        _src.user = before


def src_kind_now():
    """지금 이 스레드에 심긴 kind. 안 심겼으면 ''.

    `handle_create` 처럼 **웹 폼과 CLI 가 같은 라우트를 나눠 쓰는** 자리가
    "지금 것이 CLI 인가"를 묻는 데 쓴다 — 물어보지 않고 `web` 을 심으면
    `bin/issue-new` 가 브라우저 폼으로 둔갑한다."""
    return getattr(_src, "kind", "") or ""


def by_hand_now():
    """지금 요청이 사람 손인가 — 출처가 `web` 이고 세션 호출(`bin/console post` 등)이 아니다(이슈 #20259).
    `disposition.by_hand` 와 `create` 의 누가 바랐나(`asker_of`)가 이 한 잣대를 쓴다."""
    import auth  # 지연 import — auth 가 tracker 를 싣는다
    return src_kind_now() == "web" and not auth.session_caller()


def src_planted():
    """스레드에 **심긴** 출처 (kind, detail, session). 안 심겼으면 ('', '', '').

    `_src_now()` 와 달리 환경으로 유도하지 않는다 — 「이 요청이 `issue-new` CLI 가 보낸 것인가」처럼 심은 값만
    믿어야 하는 자리(`requirement.resolve_new` 의 `cli`)가 쓴다."""
    return (getattr(_src, "kind", "") or "", getattr(_src, "detail", "") or "",
            getattr(_src, "session", "") or "")


def _caller_detail():
    """`tracker.py` 밖 첫 프레임 `파일:줄` **과** `cwd` — 둘 다 박는다.

    `python3 -c "…"` 인라인 스크립트의 프레임 파일명은 `<string>` 이라(실측)
    `파일:줄` 만으로는 아무것도 못 가리킨다. 「디버그」 사고가 정확히 그
    꼴이었고 쓸모 있는 단서는 cwd 하나였다 — 그것만으로 "어느 워크트리의 어느
    판이 쳤나"가 나온다. 한쪽이라도 빠지면 추적이 다시 전사 뒤지기가 된다."""
    here = os.path.abspath(__file__)
    frame = "?"
    try:
        for f in reversed(traceback.extract_stack()[:-1]):
            if os.path.abspath(f.filename) != here:
                frame = f"{f.filename}:{f.lineno}"
                break
    except Exception:  # noqa: BLE001 — 출처를 못 캐는 것이 등록을 막으면 안 된다
        pass
    try:
        cwd = os.getcwd()
    except OSError:  # 지워진 디렉토리에서 돌 수 있다
        cwd = "?"
    return f"tracker 직접 호출 {frame} · cwd {cwd}"


def _src_now():
    """지금 이 호출의 출처 (kind, detail, session).

    **유도는 그물이지 정본이 아니다** — A2 표에 오른 경로는 전부 `src=` 를
    넘기거나 `set_src()` 로 심으므로 여기까지 오지 않는다. 여기 오는 것은
    표에 없는 경로뿐이고, 그때 `src_detail` 은 호출 자리다. 둘을 섞지 마라.

    스레드 값이 없으면 HTTP 를 안 탔다는 뜻이다. 그때는 **kind 만 환경으로
    가르고**(`WATCHDOG_BATCH_JOB`→batch · `CLAUDE_CODE_SESSION_ID`→session ·
    둘 다 없으면 direct) detail 은 세 갈래 모두 호출 자리를 박는다.

    「디버그」 사고를 잡는 자리는 `direct` 가 아니라 `session` 이다 — 세션
    Bash 환경에는 `CLAUDE_CODE_SESSION_ID` 가 실제로 들어 있고 서브에이전트도
    부모 id 를 물려받으므로(실측), 세션이 모듈을 직접 불러 만든 이슈는 세션
    id 가 박힌 채 `session` 으로 잡힌다. `direct` 는 그보다 바깥(사람 REPL·
    cron·세션 밖 스크립트)에 남는 마지막 그물이다."""
    kind = src_kind_now()
    if kind:
        return (kind, getattr(_src, "detail", "") or "",
                getattr(_src, "session", "") or "")
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if os.environ.get("WATCHDOG_BATCH_JOB", "").strip():
        kind = "batch"
    elif sid:
        kind = "session"
    else:
        kind = "direct"
    return kind, _caller_detail(), sid[:8]


def _src_value(src):
    """`create(src=…)` 인자 → (kind, detail, session) 정규형.

    src=None 이면 `_src_now()` 유도. 값을 주면 `(kind, detail)` 2-튜플도
    받는데, 그때(또는 세션 칸이 비었을 때)는 **스레드에 심긴 세션을
    물려받는다** — `_spawn_child`·`handle_handoff_api` 처럼 CLI 가 부르는
    자식 생성 자리가 세션 id 를 잃지 않게 하는 길이다."""
    if src is None:
        kind, detail, session = _src_now()
    else:
        p = tuple(src) + ("", "")
        kind, detail, session = p[0], p[1], p[2]
        session = session or getattr(_src, "session", "") or ""
    kind = kind if kind in SRC_KINDS else "direct"
    return kind, (detail or "")[:_SRC_DETAIL_MAX], (session or "")[:8]


class IssueIdCeiling(ValueError):
    """새 이슈 번호가 site `[issue] id_ceiling` 을 넘는다(이슈 #1165 A7) — 만들기를 거절한다.

    `create` 의 다른 거절(빈 제목·허용 목록 밖)처럼 None 으로 접지 않는다: None 은 부르는 쪽마다 「등록 실패」
    한 줄로 읽혀 번호 공간이 찼다는 사실이 안 보이고, 사람이 상한을 올리거나 옮기기를 고쳐야 풀리는 일이다."""


def _next_issue_seq(conn):
    """AUTOINCREMENT 가 다음에 낼 이슈 번호 — `sqlite_sequence` 의 값(없으면 0) + 1."""
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='issue'").fetchone()
    return (int(r[0]) if r and r[0] is not None else 0) + 1


def bump_next_id(conn, table, next_id, *, commit=True):
    """`table` 의 다음 번호를 `next_id` 이상으로 올린다(이슈 #2294 판 B 3.5) — `sqlite_sequence` 의 그 표 값을
    `next_id - 1` 로. 이미 그보다 크면 아무것도 안 한다(번호는 내려가지 않는다). `table` 은 이 DB 의 표여야 한다.

    `commit=False` 면 커밋하지 않는다 — 여러 표의 최댓값 재기와 올리기를 한 트랜잭션에 넣는 호출자(판 E 의 번호
    맞추기)가 커밋하거나 되돌린다. 파이썬 sqlite3 가 첫 쓰기 앞에 여는 암묵 트랜잭션을 그대로 쓴다(`update` 와 같다)."""
    if isinstance(next_id, bool) or not isinstance(next_id, int) or next_id < 1:
        raise ValueError(f"다음 번호는 1 이상의 정수다: {next_id!r}")
    if not isinstance(table, str) or table not in _table_names(conn):
        raise ValueError(f"없는 표다: {table!r}")
    want = next_id - 1
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
    if r is not None and r[0] is not None and int(r[0]) >= want:
        return
    # sqlite_sequence 는 AUTOINCREMENT 표에 첫 행이 들어갈 때 행이 생긴다 — 빈 표면 아직 없다.
    if r is not None:
        conn.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (want, table))
    else:
        conn.execute("INSERT INTO sqlite_sequence(name, seq) VALUES(?, ?)", (table, want))
    if commit:
        conn.commit()


def bump_next_issue_id(conn, next_id):
    """다음 이슈 번호를 `next_id` 이상으로 올린다(이슈 #1165 A7) — `bump_next_id(conn, "issue", next_id)` 다.
    옮기기(`migrate import` 는 그날 최댓값 + 1, `migrate seal` 은 20001)만 부른다. 커밋한다."""
    bump_next_id(conn, "issue", next_id)


def _inherited_req_id(conn, parent_id):
    """부모가 만들 자식이 물려받을 요건 번호(이슈 #1556) — 부모가 요건이면 부모 번호, 아니면 부모의 req_id,
    없는 부모면 None."""
    p = conn.execute("SELECT id, is_req, req_id FROM issue WHERE id=?", (parent_id,)).fetchone()
    if p is None:
        return None
    return p["id"] if p["is_req"] else p["req_id"]


def create(conn, title, *, body="", state="open", prio="normal", tags="",
           due=None, today_on=None, source="", source_url="",
           kind="normal", requester="", channel="", promised=None, size=None,
           parent_id=None, owner="", src=None,
           is_req=0, req_id=None, inherit_req=True, recipient="", mail_thread="",
           projects=(), assignee=None, refused=None, src_mid="", from_id=None):
    """이슈 하나. 제목이 비거나 상태/우선순위/kind/size/owner 가 허용 목록 밖이면
    None. kind 가 이슈인데(`HIDDEN_KINDS` 밖) size 가 비어도 None(이슈 #703 크기 게이트,
    아래 INSERT 앞 주석 참조). source 가 이미 있으면 None(회의록 중복 등록).
    parent_id 가 있으면 그 이슈의 후속(계보 사슬, 이슈 #30) — 정수가 아니면 None.

    요건 줄(이슈 #1556): `is_req` 가 참이면 이 행이 요건이다. `req_id` 를 안 주고(None) `inherit_req` 가 참이면
    parent_id 의 부모가 요건일 때 그 번호를, 부모가 어느 요건에 달려 있으면 부모의 req_id 를 물려받는다 —
    부모를 받는 세 길(후속 폼·후속 API·CLI)이 모두 이 함수 하나를 지나므로 승계 자리는 여기 하나다.
    `inherit_req=False` 면 물려받지 않는다. 요건 행은 req_id 를 갖지 않는다.

    src=(kind, detail[, session]) 는 **이 이슈를 만든 경로**다(이슈 #619).
    안 주면 `_src_now()` 가 유도한다 — 유도는 그물이고 정본은 경로마다
    명시하는 값이다(A2 표). 세션 칸을 빼면 스레드에 심긴 세션을 물려받는다.

    **`src_kind` 가 빈 채로 행이 만들어지는 길은 없다** — `_src_value` 가
    허용 목록 밖을 'direct' 로 접고, 그래도 빈 값이 오면 아래 INSERT 직전이
    한 번 더 메운다. 화면의 사각 표시(`direct`·`session`)가 읽을 값이 없으면
    이 판이 하려던 일 자체가 무의미해진다.

    `projects` 는 묶을 프로젝트 id 목록이다 — 만든 뒤 `set_issue_projects` 로 잇는다(팀 판정이 만들 때 한 번에
    서야 해서 받는다, 이슈 #2294 판 C 3.6). `assignee` 는 팀 이슈의 담당이고 개인 이슈는 보지 않는다(spec 3.9).
    `refused` 에 목록을 주면 서버의 거절(`teamsync.NotTeam`)을 거기 담고, `not_team` 아닌 거절도 올라갈 차례에 세우지
    않고 개인으로 둔다 — 보냈는지를 그 자리에서 말해야 하는 화면 보내기가 쓴다(이슈 #20110). 거절된 이슈는 `projects` 에도
    묶지 않는다: 묶으면 「팀으로 올리기」가 서고, 거기서 올린 이슈는 담당이 보낸 사람이라 받을 사람에게 안 간다. 거절 로그는 까닭을
    받은 부르는 쪽이 남긴다.

    `from_id` 는 처음 쪽 이슈다(이슈 #20134 판 2) — 안 주면 세션이 친 `issue-new` 가 그 세션이 붙은 이슈로 유도한다(`_resolve_from`).
    부모 칸이 있으면 비우고, 없는 이슈·조각·허브는 처음 쪽이 못 된다. 만들 때 한 번만 채운다.

    누가 바랐나(`asker`, 이슈 #20259)도 같은 자리에서 `asker_of` 한 규칙으로 한 번 적는다.

    **팀 길(판 C 3.5·3.6).** 합류한 콘솔에서 `teamsync.judge` 가 팀 조건이면 서버에 먼저 만든다
    (`teamsync.create_remote`). 받으면 서버 번호로 넣고(표지 안 — 보낼 칸 0줄), 못 닿으면 개인 번호로 만들고
    `team_pending` 에 그 요청을 적는다(올리기가 같은 `op_id` 로 다시 보낸다). 서버가 `422 not_team` 이면 개인으로
    두고 로그 한 줄을 남긴다. 합류하지 않은 콘솔과 서버 DB 는 `teamsync` 를 싣지도 않는다."""
    title = (title or "").strip()
    size = size or None
    promised = promised or None
    # 크기 게이트(이슈 #703 spec §6.1.1) — **출처를 안 본다.**
    # 초안은 src_kind 로 가르려 했는데 두 번 어긋난다: cli·session 만 세면
    # 후속(handle_followup 이 src=("child",…) 를 심는다 — 적체의 66%)이
    # 통째로 빠져나가고, src_kind != 'web' 로 뒤집으면 사람이 상세 계보
    # 카드에서 만드는 후속까지 막힌다. 그 폼도 child 를 심는다.
    # 그래서 게이트는 "size 가 비면 거절" 하나이고, 대신 모든 생성 경로가
    # 값을 갖는다(그물: tests/test_size_gate.py 의 공급 전수 검사).
    # 조각·일반 대화(HIDDEN_KINDS)는 issue_task 뷰 밖이라 판정 큐에 안 든다 —
    # 크기를 물을 대상이 아니다. 면제 조건이 kind 하나인 것이 요점이다.
    if kind not in HIDDEN_KINDS and not size:
        return None
    # owner 게이트(이슈 #703 spec §6.1.2 · §14 불변식).
    # 사람이 클릭한 것만 확정 담당이 된다. 세션이 자기 후속에 claude 를 박을
    # 수 있으면 그 이슈는 ⬜ 를 건너뛰고 큐 → 🟢 → 자동 발사로 흘러, 사람이
    # 한 번도 안 본 일에 세션이 붙는다. 공리 2 의 마지막 그물이 여기다.
    # 거르는 자리를 tracker 한 곳에 두는 이유: 라우트마다 흩으면 다음에
    # 생기는 라우트가 조용히 빠진다.
    # 사람의 클릭 말고 열린 출처는 `OWNER_GATE_OPEN` 의 `steward`(이슈 #914)
    # 하나다 — 근거는 그 상수 주석.
    owner_hint = ""
    if owner == "claude" and src_kind_now() not in OWNER_GATE_OPEN:
        owner, owner_hint = "", "claude"
    if (not title or state not in STATES or prio not in PRIOS or
            kind not in KINDS or (size is not None and size not in SIZES) or
            owner not in OWNERS):
        return None
    if parent_id is not None:
        try:
            parent_id = int(parent_id)
        except (TypeError, ValueError):
            return None
    is_req = 1 if is_req else 0
    if is_req:
        req_id = None
    elif req_id is None and inherit_req and parent_id is not None:
        req_id = _inherited_req_id(conn, parent_id)
    elif req_id is not None:
        try:
            req_id = int(req_id)
        except (TypeError, ValueError):
            return None
    # 번호 상한(이슈 #1165 A7) — 0 이면 없다(개인 모드). 다음 번호를 INSERT 앞에서 잰다: AUTOINCREMENT 는
    # 넘어도 그대로 내고, 한 번 낸 번호는 행을 지워도 돌아오지 않는다.
    ceiling = config.issue_id_ceiling()
    if ceiling and _next_issue_seq(conn) > ceiling:
        raise IssueIdCeiling(f"이슈 번호가 상한 {ceiling} 에 닿았다 — 새 이슈를 만들지 않았다(site [issue] id_ceiling)")
    now = _now()
    s_kind, s_detail, s_session = _src_value(src)
    # 팀 길(이슈 #2294 판 C 3.5·3.6) — 로컬 검사를 다 지난 뒤, INSERT 앞에서 서버에 먼저 만든다.
    ts = _teamsync(conn)
    team_plan = None
    projects = list(projects or ())
    if ts is not None and kind not in HIDDEN_KINDS:      # 조각·일반 대화는 개인 번호로만 산다
        tags, projects, assignee = ts.inherit(conn, parent_id, tags, projects, assignee)
        if ts.judge(conn, tags, projects, parent_id, kind=kind):
            # 아래 INSERT 가 막을 중복 — 서버에 고아 팀 이슈를 남기지 않게 먼저 거른다(조각의 출처는 보지 않는다:
            # 그 드문 부딪힘은 INSERT 가 막고, 서버에 남은 팀 이슈는 받기가 들인다)
            if source and conn.execute("SELECT 1 FROM issue_task WHERE source=?", (source,)).fetchone():
                return None
            team_plan = ts.create_remote(conn, dict(title=title, body=body or "", state=state, prio=prio, kind=kind,
                                                    size=size, tags=norm_tags(tags), due=due or None, owner=owner,
                                                    parent_id=parent_id, assignee=assignee or ""),
                                         projects, (s_kind or "direct", s_detail),
                                         strict=refused is not None)
            if refused is not None and isinstance(team_plan, ts.NotTeam):
                refused.append(team_plan)
    created = ts is not None and isinstance(team_plan, ts.Created)
    pending = ts is not None and isinstance(team_plan, ts.Pending)
    # 사람 칸(팀 콘솔 P3) — 만든 요청의 사람(스레드에 심긴 사람, 없으면 NULL).
    who = src_user_now()
    created_by = who
    cols = ("title,body,state,prio,tags,due,today_on,"
            "source,source_url,created,updated,kind,requester,channel,"
            "promised,size,parent_id,owner,owner_hint,src_kind,src_detail,"
            "src_session,created_by,owner_user,is_req,req_id,recipient,mail_thread,src_mid")
    vals = (title, body or "", state, prio, norm_tags(tags), due or None,
            today_on or None, source or "", source_url or "", now, now,
            kind, requester or "", channel or "", promised, size, parent_id,
            owner, owner_hint, s_kind or "direct", s_detail, s_session,
            created_by, who if owner == "me" else None,
            is_req, req_id, recipient or "", mail_thread or "", _mid_ok(src_mid))
    if created or pending:
        # 담당은 팀 이슈만 본다(spec 3.9) — 못 닿아 개인 번호로 만든 팀 이슈는 올라갈 때 쓸 값을 둔다
        cols, vals = cols + ",assignee", vals + (assignee or "",)
    new_id = None
    if created:
        # 서버 번호로 넣는다 — 표지 안이라 트리거가 보낼 칸에 줄을 쓰지 않는다(서버가 이미 안다)
        new_id = int(team_plan.row["id"])        # 표지 앞 — 번호가 깨진 응답이 표지를 남기지 않게
        _teamschema().mark_applying(conn, "create")
        if ts.is_left(conn):
            # 쓰기 잠금을 쥔 뒤 다시 본다 — 요청이 날아가는 사이 `leave --purge` 가 끝났으면 서버 번호로 넣지 않고
            # 개인 이슈로 만든다(지운 팀 행을 되살리지 않는다, 떠난 콘솔의 새 이슈는 개인이다 — 판 5 리뷰)
            conn.rollback()
            created, team_plan, new_id = False, None, None
        elif conn.execute("SELECT 1 FROM issue WHERE id=?", (new_id,)).fetchone() is not None:
            cols = None      # 받기가 그 서버 행을 먼저 넣었다 — 다시 넣지 않고 아래 넣기로 맞춘다
            conn.execute("UPDATE issue SET tags=? WHERE id=?", (norm_tags(tags), new_id))      # 서버가 모르는 구동기 표식까지
        else:
            cols, vals = "id," + cols, (new_id,) + vals
    try:
        if cols is not None:
            cur = conn.execute(f"INSERT INTO issue({cols}) VALUES({','.join('?' * len(vals))})", vals)
            new_id = cur.lastrowid
    except sqlite3.IntegrityError:
        if created:
            conn.rollback()  # 표지를 남기지 않는다
        return None
    try:
        # 처음 쪽 이슈(이슈 #20134 판 2) — 새 번호가 정해진 자리에서 한 번. 받기가 서버 행을 먼저 넣은 갈래(`cols is None`)도 쓴다
        # (그 행은 이 PC 칸을 모른다). 같은 커밋 안이라 만들었는데 칸만 빈 순간이 없다.
        origin_id = _resolve_from(conn, new_id, from_id, parent_id, s_kind, s_detail, s_session)
        if origin_id is not None:
            conn.execute("UPDATE issue SET from_id=? WHERE id=?", (origin_id, new_id))
        # 누가 바랐나(이슈 #20259) — 처음 쪽 이슈를 정한 뒤 같은 커밋 안에서 한 번. 받기가 먼저 넣은 갈래도 쓴다(from_id 와 같다)
        conn.execute("UPDATE issue SET asker=? WHERE id=?", (
            asker_of(conn, src_kind=s_kind or "direct", src_mid=_mid_ok(src_mid), parent_id=parent_id,
                     src_session=s_session, from_id=origin_id, by_hand=by_hand_now(), new_id=new_id,
                     tags=(conn.execute("SELECT tags FROM issue WHERE id=?", (new_id,)).fetchone() or {"tags": ""})["tags"]),
            new_id))
        _create_rest(conn, new_id, parent_id, state, s_session, s_kind, s_detail, fresh=cols is not None)
        if created:
            _apply_created(conn, ts, new_id, team_plan.row, projects)
        elif pending:
            conn.execute("INSERT INTO team_pending(issue_id, at, op_id, body) VALUES(?, ?, ?, ?)",
                         (new_id, now, team_plan.op_id, team_plan.body))
        conn.commit()
    except BaseException:
        if created and conn.in_transaction:
            conn.rollback()  # 표지가 커밋되면 모든 연결의 트리거가 꺼진다
        raise
    if not created and projects and not refused:
        # 만들기는 이미 커밋됐다 — 연결 실패를 예외로 올리면 부르는 쪽이 「아무것도 안 됐다」로 접어 재시도가
        # 중복을 만든다(handle_followup 의 등록-후-실패 계약). 남기고 번호를 돌려준다.
        try:
            set_issue_projects(conn, new_id, projects)
        except sqlite3.Error:
            traceback.print_exc()
    if ts is not None and isinstance(team_plan, ts.NotTeam) and not refused:
        add_log(conn, new_id, f"팀 서버가 팀 이슈로 받지 않았다({team_plan.message})", src=("sync", ""))
    return new_id


def _teamsync(conn):
    """합류한 DB 면 `teamsync` 모듈, 아니면 None — 합류하지 않은 콘솔과 서버 DB 는 그 모듈을 싣지 않는다
    (이슈 #2294 판 C 3.5)."""
    if not teamrange.joined(conn):
        return None
    import teamsync  # 합류했을 때만 — 맨 위에서 싣지 않는다
    return teamsync


def teamsync_for_issue(conn, iid):
    """합류한 콘솔의 팀 번호대 이슈면 `teamsync` 모듈, 아니면 None — 결정·리포트·첨부의 서버 먼저 자리가 부른다
    (이슈 #2294 판 C 3.5). 합류하지 않았으면 그 모듈을 싣지 않는다."""
    ts = _teamsync(conn)
    return ts if ts is not None and teamrange.is_team_id(conn, "issue", iid) else None


_TEAM_BLOB_TABLE = {"file": "issue_file", "report": "issue_report"}


def fetch_team_blob(conn, kind, iid, xid, path, **wait):
    """화면이 연 첨부(`kind="file"`)·리포트(`"report"`)의 본문 파일이 디스크에 없으면 팀 서버에서 지금 받는다 → 받았나
    (이슈 #20129). 팀원의 콘솔에서 온 본문은 메타만 와 있고 `team_fetch` 줄이 `lazy` 라(`teamapply._queue_fetch`) 처음 여는 이
    자리가 받는 자리다. 서버에 묻는 것은 합류한 콘솔의 팀 이슈이고 그 행이 팀 번호대일 때뿐이다 — 개인 번호는 묻지 않는다.
    행 소속 확인(`get_file`·`get_report`)은 부르는 쪽 몫이다. `wait` 는 `teampull.fetch_now` 의 `timeout`."""
    if os.path.exists(path) or teamsync_for_issue(conn, iid) is None \
            or not teamrange.is_team_id(conn, _TEAM_BLOB_TABLE[kind], xid):
        return False
    import teampull          # 합류한 콘솔만 싣는다
    return teampull.fetch_now(conn, kind, xid, **wait)


def console_login(conn):
    """합류한 콘솔의 사람(`team.login`), 아니면 None — 세션이 연 팀 이슈의 담당이 비지 않게 하는 마지막 값(이슈 #20177).
    빈 담당이면 머지 뒤 자동 발사·예약 발사가 「담당이 비어」로 멈춘다. 개인 이슈는 담당을 보지 않아 넘겨도 버려진다."""
    ts = _teamsync(conn)
    return (ts.login(conn) or None) if ts is not None else None


def team_was(conn, iid):
    """고치기 앞 — 합류한 콘솔의 개인 이슈면 지금 팀 조건인가(`teamsync.judge_issue`), 아니면 None(뒤에서 볼 것이
    없다). 합류하지 않았으면 `teamsync` 를 싣지도 않는다(이슈 #2294 판 C 3.6). 짝은 `team_gained` 다."""
    ts = _teamsync(conn)
    if ts is None or teamrange.is_team_id(conn, "issue", iid):
        return None
    return ts.judge_issue(conn, iid)


def team_gained(conn, iid, was):
    """고치기 뒤 — 개인 이슈가 팀 조건을 새로 얻었으면 「팀 조건이 됐다」 로그 한 줄(`teamsync.note_gained`, 알림
    없음). 그 실패는 저장을 되돌리지 않는다 — 고치기는 이미 커밋됐다."""
    if was is None:
        return
    try:
        _teamsync(conn).note_gained(conn, iid, was)
    except Exception as e:  # noqa: BLE001
        print(f"[tracker] 팀 조건 로그 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)


# 사람 발사 표지(이슈 #2294 판 C 3.9) — 입구가 세우는 스레드 지역 표지. 출처(`_src`)와 같은 꼴의 자리에 둔다 — 입구를
# 감싸는 장식이 합류 안 한 콘솔에서 `teamsync` 를 싣지 않게(`teamsync.manual_launch`·`in_manual`·`carry_manual` 은 이것을
# 그대로 잇는다).
_manual = threading.local()


@contextlib.contextmanager
def manual_launch():
    """사람 발사 입구의 문맥 — **사람의 요청일 때만** 표지를 세운다. 사람의 요청은 스레드에 심긴 출처가 `web`(콘솔
    POST)이거나 `cli`(사람 터미널)이고 세션 머리가 없는 것이다. 세션이 친 CLI 는 `X-Watchdog-Session` 머리가 실려
    표지가 안 선다. 출처 값으로 사람 발사를 가르지 않는 까닭은 사람이 결정에 답한 요청 안에서 도는 자동 재개도
    `web` 이기 때문이다(spec 3.9 갈림 F2) — 그래서 표지는 입구만 세운다. 나올 때 앞 값으로 되돌린다."""
    kind, _detail, session = src_planted()
    before = getattr(_manual, "on", False)
    if kind in ("web", "cli") and not session:
        _manual.on = True
    try:
        yield
    finally:
        _manual.on = before


def in_manual():
    """지금 이 스레드가 사람 발사 입구의 표지 안인가."""
    return bool(getattr(_manual, "on", False))


@contextlib.contextmanager
def hand_press(preview=False):
    """사람이 눌러 띄우는 발사인데 담당은 넘겨받지 않는 자리(코드 코멘트, 이슈 #20676) — 사람의 요청일 때만 `pressed()` 가 참이다. `preview` 는
    출처를 묻지 않고 참이다: 누르면 될지를 미리 보이는 화면의 GET 과, 사람이 열어 두면 다시 띄우는 쪽이 없는 대화(`plainchat`)다."""
    kind, _detail, session = src_planted()
    before = getattr(_manual, "press", False)
    _manual.press = before or preview or kind in ("web", "cli") and not session
    try:
        yield
    finally:
        _manual.press = before


@contextlib.contextmanager
def unattended():
    """사람의 요청 안에서 저절로 띄우는 자리(이슈 #20676) — 두 표지를 내린다. 사람이 누른 것은 다른 이슈다."""
    before = {k: getattr(_manual, k, False) for k in ("on", "press")}
    _manual.on = _manual.press = False
    try:
        yield
    finally:
        _manual.__dict__.update(before)


def pressed():
    """지금 띄우는 것이 사람이 누른 것인가 — 담당 넘겨받기(`in_manual`)보다 넓다. 등록에서 지운 PC 의 이슈를 띄울지 가른다(`sessguard`)."""
    return in_manual() or bool(getattr(_manual, "press", False))


def carry_manual(fn):
    """지금 스레드의 `in_manual()` 값을 잡아 두었다가 `fn` 을 부를 때 그 스레드에 다시 세운다 — 입구가 발사를 다른
    스레드로 넘길 때 `threading.Thread(target=carry_manual(fn))` 로 쓴다(판 C 계획 Review Focus 1)."""
    on = in_manual()

    @functools.wraps(fn)
    def run(*a, **kw):
        before = getattr(_manual, "on", False)
        _manual.on = on
        try:
            return fn(*a, **kw)
        finally:
            _manual.on = before
    return run


def manual_entry(fn):
    """사람 발사 입구를 `manual_launch()` 로 감싸는 장식 — 입구 다섯(`issues.handle_session_launch`·`inbox.handle_launch`
    ·`sessionlist.handle_launch`·`delegate_view.handle_bundle_launch`, 다섯째 `bin/issue-launch` 는 첫째를 지난다)과
    맡는 방식 폼(`issues.handle_update`·`handle_set`·`handle_api_update`)이 쓴다. 기술지원 시작(`fieldstart.start`)은 문맥을
    바로 세운다."""
    @functools.wraps(fn)
    def run(*a, **kw):
        with manual_launch():
            return fn(*a, **kw)
    return run


def mine_clause(conn, col):
    """자동 일의 고르는 조회에 더할 「내 담당만」 조건(이슈 #2294 판 C 3.9, `teamsync.mine_clause`) — 합류 안 했으면
    `"1"` 이고 `teamsync` 를 싣지 않는다."""
    ts = _teamsync(conn)
    return "1" if ts is None else ts.mine_clause(conn, col)


def auto_clause(conn, col):
    """배치가 제 판단으로 이슈를 고르는 조회에 더할 조건(이슈 #20690, `teamsync.auto_clause`) — 「내 담당만」에 「이 PC 가 팀 이슈를
    자동으로 맡나」를 더한 것이다. 합류 안 했으면 `"1"` 이고 `teamsync` 를 싣지 않는다."""
    ts = _teamsync(conn)
    return "1" if ts is None else ts.auto_clause(conn, col)


def team_auto_here(conn, iid):
    """이 PC 의 자동 길이 이슈 `iid` 를 골라도 되나(이슈 #20524, `teamsync.auto_here`) — 합류 안 했으면 참이고 `teamsync` 를
    싣지 않는다."""
    ts = _teamsync(conn)
    return ts is None or ts.auto_here(conn, iid)


def unassigned_clause(conn, col):
    """자동 깨우기가 「담당이 비어 안 뜬다」로 남길 팀 이슈만 고르는 조건(이슈 #20113, `teamsync.unassigned_clause`) — 합류 안
    했으면 `"0"` 이고 `teamsync` 를 싣지 않는다."""
    ts = _teamsync(conn)
    return "0" if ts is None else ts.unassigned_clause(conn, col)


def unassigned_team(conn, iid):
    """담당이 빈 팀 이슈인가(이슈 #20113, `teamsync.is_unassigned`) — 어느 PC 의 자동 일도 고르지 않는 이슈다. 합류 안 했으면
    거짓이고 `teamsync` 를 싣지 않는다."""
    ts = _teamsync(conn)
    return ts is not None and ts.is_unassigned(conn, iid)


def team_mark(conn, iid, assignee=None):
    """이슈 하나의 팀·개인 표지(이슈 #2294 판 C 3.9, 상세 머리·번호 후보 카드) → (글, 알약 갈래). 합류하지 않았으면
    `("", "")` — 표지를 그리지 않는다. 팀 번호대가 아니면 「개인」, 팀이면 「팀 · 담당 <아이디>」(사람이 꺼졌으면
    「팀 · 담당(꺼짐) <아이디>」)·「팀 · 담당 없음」. `assignee` 를 안 주면 행에서 읽는다. `teamsync` 를 싣지 않는다."""
    if not teamrange.joined(conn):
        return "", ""
    if not teamrange.is_team_id(conn, "issue", iid):
        return "개인", "idle"
    if assignee is None:
        r = conn.execute("SELECT assignee FROM issue WHERE id=?", (iid,)).fetchone()
        assignee = (r[0] if r is not None else "") or ""
    if not assignee:
        return "팀 · 담당 없음", "warn"
    try:
        off = conn.execute("SELECT disabled FROM team_person WHERE login=?", (assignee,)).fetchone()
    except sqlite3.OperationalError:       # 표가 아직 없다(합류 중)
        off = None
    if off is not None and off[0]:
        return f"팀 · 담당(꺼짐) {assignee}", "warn"
    return f"팀 · 담당 {assignee}", "ok"


def team_filter_sql(conn, which, tbl="issue_task"):
    """목록 「팀」 거르기(이슈 #2294 판 C 3.9) → SQL 조건 조각(앞에 ` AND `). `which` 는 `mine`(내 담당 — `mine_clause`)·
    `none`(담당 없음)·`others`(남의 담당). 셋 다 팀 번호대 이슈만 남긴다. 합류하지 않았거나 모르는 값이면 빈 글(거르지
    않는다). `tbl` 은 바깥 조회의 이슈 표 이름(부르는 쪽 코드의 상수 — `mine_clause` 의 하위 조회 안에서 바깥 열을
    가리키려면 표 이름을 붙여야 한다). 번호대·로그인은 그 DB 에서 읽어 숫자·하위 조회로 박는다."""
    pair = (teamrange.ranges_of(conn) or {}).get("issue")
    if pair is None or which not in ("mine", "none", "others"):
        return ""
    col, who = f"{tbl}.id", f"{tbl}.assignee"
    team = f"{col} BETWEEN {int(pair[0])} AND {int(pair[1])}"
    if which == "mine":
        return f" AND {team} AND {mine_clause(conn, col)}"
    if which == "none":
        return f" AND {team} AND {who}=''"
    return f" AND {team} AND {who}<>'' AND {who} IS NOT (SELECT value FROM setting WHERE key='team.login')"


def is_mine(conn, iid):
    """`mine_clause` 의 한 이슈 판정(`teamsync.is_mine`) — 합류 안 했거나 팀 번호대가 아니면 참."""
    ts = teamsync_for_issue(conn, iid)
    return True if ts is None else ts.is_mine(conn, iid)


def _teamschema():
    import teamschema  # 표준 라이브러리만 싣는 모듈이지만 합류한 길에서만 부른다
    return teamschema


def _apply_created(conn, ts, iid, row, projects):
    """서버가 만든 팀 이슈를 넣은 뒤(표지 안) — 서버가 채운 칸(`created_login`·`sync_seq` 등)을 넣고 로컬 프로젝트
    연결을 전부 날 SQL 로 잇는다(개인 프로젝트 연결도 로컬에는 둔다). 표지를 지운다 — 커밋은 호출자."""
    import teamapply  # 합류한 길에서만
    ctx = teamapply.Ctx(ranges=teamrange.ranges_of(conn) or {}, me=ts.login(conn), after=[])
    teamapply.apply_issue_row(conn, row, ctx=ctx)
    for pid in dict.fromkeys(projects):
        if str(pid).strip().isdecimal() and conn.execute("SELECT 1 FROM project WHERE id=?", (int(pid),)).fetchone():
            conn.execute("INSERT OR IGNORE INTO issue_project(issue_id, project_id) VALUES(?, ?)", (iid, int(pid)))
    _teamschema().unmark_applying(conn)


def is_chat(row):
    """일반 대화 행인가(이슈 #20544) — `kind` 가 `CHAT_KIND` 다. dict 든 `sqlite3.Row` 든 받고, None 이거나 칸이 없으면 거짓이다."""
    return bool(row) and "kind" in row.keys() and row["kind"] == CHAT_KIND


def is_hub(row):
    """허브 이슈인가(이슈 #20134 판 2) — 쉼표 태그 원소에 `HUB_TAGS` 하나가 있거나 제목이 `HUB_TITLE_HEAD` 로 시작하거나
    일반 대화(`is_chat`)다. None 이면 거짓. 허브에서 생긴 이슈는 허브에 잇지 않고 저마다 처음 이슈다."""
    if not row:
        return False
    tags = {t.strip() for t in (row["tags"] or "").split(",")}
    return bool(tags & set(HUB_TAGS)) or (row["title"] or "").startswith(HUB_TITLE_HEAD) or is_chat(row)


def is_window(row):
    """창 이슈인가(이슈 #20259) — 쉼표 태그 원소에 `WINDOW_TAGS` 하나가 있거나 제목이 `HUB_TITLE_HEAD` 로 시작하거나
    일반 대화(`is_chat`)다 — 셋 다 사람이 말을 건 자리다.
    `is_hub` 에서 조정 이슈만 뺀 꼴이다. None 이면 거짓."""
    if not row:
        return False
    tags = {t.strip() for t in (row["tags"] or "").split(",")}
    return bool(tags & set(WINDOW_TAGS)) or (row["title"] or "").startswith(HUB_TITLE_HEAD) or is_chat(row)


def is_auto(row):
    """세션이 연 이슈인가(이슈 #20259) — `asker` 가 `auto` 다. dict 든 `sqlite3.Row` 든 받고, 칸이 없거나 빈 값(채우기 전·받기로
    들어온 팀 행)이나 `me` 면 거짓이다."""
    if not row:
        return False
    keys = row.keys()
    return "asker" in keys and row["asker"] == "auto"


# 고객 약속 태그(이슈 #20259 결정 20259.6) — 회의록에서 세션이 뽑아도 사람이 고객에게 한 약속이라 늘 사람 쪽이다
PROMISE_TAG = "약속"


def asker_of(conn, *, src_kind, src_mid, parent_id, src_session, from_id, by_hand, new_id, tags=""):
    """새 이슈를 누가 바랐나(이슈 #20259 설계 4.1) — `me`(사람이 바란 일)|`auto`(세션·배치가 스스로 연 이슈). 위에서 처음 맞는
    줄이 이긴다:
    0. 태그에 「약속」(`PROMISE_TAG`)이 원소로 있다 → `me`(결정 20259.6 — 회의록 약속은 세션이 뽑아도 사람이 바란 일)
    1. 사람 글 번호(`src_mid`)가 있고 결정 답(`dec-…`)이 아니다 → `me`
    2. 웹·따옴(`web`·`ingest`), 또는 사람 손(`by_hand`)인 후속 → `me`
    3. 후속이면 부모를 따른다 — 부모가 `auto` 면 `auto`, 그 밖(빈 값·없는 부모)은 `me`
    4. 위임 처분·이슈 정리자·배치·바깥 도구(`dispose`·`steward`·`batch`·`tool`) → `auto`
    5. 세션이 연 것(`cli`·`session` 이고 세션 칸이 있다) — 그 세션이 붙은 이슈(새 이슈 자신 빼고)에 창이 있으면 `me`, 조정 이슈가
       있으면 `auto`, 처음 쪽 이슈(`from_id`)가 정해졌으면 `auto`, 어느 이슈에도 안 붙었거나 일하던 이슈를 하나로 못 정하면 `me`
    6. 그 밖 → `me`
    만들 때 한 번 부르고(`create`), 옛 행은 `fill_asker` 가 같은 규칙으로 채운다."""
    if PROMISE_TAG in [t.strip() for t in (tags or "").split(",")]:
        return "me"
    mid = (src_mid or "").strip()
    if mid and not mid.startswith("dec-"):
        return "me"
    if src_kind in ("web", "ingest") or (by_hand and parent_id is not None):
        return "me"
    if parent_id is not None:
        prow = conn.execute("SELECT asker FROM issue WHERE id=?", (parent_id,)).fetchone()
        return "auto" if is_auto(prow) else "me"
    if src_kind in ("dispose", "steward", "batch", "tool"):
        return "auto"
    if src_kind in ("cli", "session") and src_session:
        ids = {r[0] for r in conn.execute(
            "SELECT issue_id FROM issue_session WHERE substr(bg_id,1,8)=? AND issue_id<>?",
            (src_session[:8], new_id))}
        rows = [r for r in (conn.execute("SELECT kind, tags, title FROM issue WHERE id=?", (i,)).fetchone()
                            for i in sorted(ids)) if r is not None]
        if any(is_window(r) for r in rows):
            return "me"
        if any(has_coord_tag(r["tags"]) for r in rows):
            return "auto"
        if from_id is not None:
            return "auto"
        return "me"
    return "me"


def set_asker(conn, iid, to, *, line=None, commit=True):
    """누가 바랐나를 `to` 로 옮긴다(이슈 #20259) — 읽히는 값(`is_auto`)이 바뀔 때만 쓰고 `line` 이 있으면 로그 한 줄을 남긴다.
    바뀌었으면 True. `to` 가 `ASKERS` 밖이면 ValueError. 빈 값 행을 `me` 로 옮기는 것은 읽히는 값이 같아 쓰지 않는다."""
    if to not in ASKERS:
        raise ValueError(f"누가 바랐나 값이 아니다: {to!r}")
    if to == "auto":
        cur = conn.execute("UPDATE issue SET asker='auto' WHERE id=? AND asker<>'auto'", (int(iid),))
    else:
        cur = conn.execute("UPDATE issue SET asker='me' WHERE id=? AND asker='auto'", (int(iid),))
    if cur.rowcount != 1:
        return False
    if line:
        add_log(conn, iid, line, commit=False)
    if commit:
        conn.commit()
    return True


def _resolve_from(conn, new_id, from_id, parent_id, s_kind, s_detail, s_session):
    """새 이슈의 처음 쪽 이슈 번호(이슈 #20134 판 2, 설계서 4절) — 없으면 None. 차례대로:
    1. 부모 칸이 있으면 None(부모 칸이 이미 잇는다).
    2. `from_id` 를 주었으면 그것이 후보. 안 주었으면 세션이 친 `issue-new`(`cli`·`issue-new`)만 그 세션 id8 이 `bg_id` 앞 8자인
       행의 이슈(새 이슈 자신 제외)가 후보다 — 하나면 그것, 여럿이면 `origin='launch'` 행만 다시 봐 하나면 그것, 아니면 None.
       후보와 명시한 `from_id` 는 먼저 `forward_sealed` 로 봉한 옛 번호 → 새 번호로 바꾼다(올린 뒤 만든 이슈가 봉한 번호에 남지 않게).
       그 밖의 출처(사람 폼·배치·동기화·받아들이기·후속)는 None.
    3. 후보 행이 없거나 조각·일반 대화(`HIDDEN_KINDS`)거나 허브면 None."""
    if parent_id is not None:
        return None
    cand = None
    if from_id is not None:
        try:
            cand = forward_sealed(conn, int(from_id))
        except (TypeError, ValueError):
            return None
    elif s_kind == "cli" and s_detail == "issue-new" and s_session:
        where = "substr(bg_id,1,8)=? AND issue_id<>?"
        # 팀으로 올려 봉한 옛 번호는 새 번호로 바꿔 센다 — 올리기가 세션 행을 새 번호에 복사하므로 {옛, 새} 가 한 이슈다
        ids = {forward_sealed(conn, r[0]) for r in conn.execute(
            f"SELECT issue_id FROM issue_session WHERE {where}", (s_session[:8], new_id))} - {new_id}
        if len(ids) > 1:
            ids = {forward_sealed(conn, r[0]) for r in conn.execute(
                f"SELECT issue_id FROM issue_session WHERE {where} AND origin='launch'",
                (s_session[:8], new_id))} - {new_id}
        if len(ids) != 1:
            return None
        cand = next(iter(ids))
    if cand is None or cand == new_id:
        return None
    row = conn.execute("SELECT kind, tags, title FROM issue WHERE id=?", (cand,)).fetchone()
    if row is None or row["kind"] in HIDDEN_KINDS or is_hub(row):
        return None
    return cand


def _create_rest(conn, new_id, parent_id, state, s_session, s_kind, s_detail, *, fresh):
    """`create` 의 INSERT 뒤 — 순서(rank)와 생성 사건. 커밋은 호출자. `fresh` 가 거짓이면(받기가 먼저 넣은 서버 행)
    하지 않는다."""
    if not fresh:
        return
    # 새 등록은 목록 맨 위에 세운다(이슈 #189 4항) — rank 미부여는 _ORDER 계약상
    # rank 블록 **아래**로 떨어져, 방금 담은 이슈가 접힌 화면 밖으로 사라졌다.
    # make_next 와 같은 MIN-1 관례(음수 허용 — 다음 reorder 가 1..N 정규화).
    # 후속(parent_id)은 제외 — 접힌 목록의 자리는 사슬 root 의 rank 가 정하므로
    # 자식에게 최상위 rank 를 주면 /plan 큐만 튀고 /issues 는 그대로인 어긋남이
    # 된다(make_next 의 I1 과 같은 이유, 사슬은 이미 제 자리가 있다).
    if parent_id is None and state in ("open", "doing"):
        m = conn.execute("SELECT MIN(rank) AS m FROM issue").fetchone()["m"]
        conn.execute("UPDATE issue SET rank=? WHERE id=?",
                     (1 if m is None else m - 1, new_id))
    # 생성 이벤트(이슈 #619 A2) — 피드가 "이 이슈가 언제 어디서 생겼나"를
    # 같은 타임라인에 싣는다. `_event` 는 커밋을 안 해 호출자의 commit 에 편승한다:
    # 따로 커밋하면 등록은 됐는데 이벤트만 없는 순간이 생긴다.
    _event(conn, "create", new_id, s_session, f"{s_kind} · {s_detail}")


def get(conn, iid):
    r = conn.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone()
    return dict(r) if r else None


def issue_titles(conn, ids):
    """이슈 id 들 → `{id: 제목}`(없는 id 는 빠진다). 빈 목록이면 질의 없이 `{}` — 머지 큐 화면이 행마다 `get` 을
    부르지 않게 묶음 하나로 읽는다(이슈 #2413)."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["id"]: r["title"] for r in conn.execute(f"SELECT id, title FROM issue WHERE id IN ({marks})", ids)}


def set_launch_preset(conn, iid, *, model=None, effort=None):
    """판에 발사 옵션을 정한다(이슈 #1400) — `None` 은 안 건드리고 `''` 는 지운다. 반환은 `update()` 의 bool
    (목록 밖 값·없는 이슈·바꿀 칸 없음이면 False, 아무것도 안 바뀐다)."""
    fields = {}
    if model is not None:
        fields["launch_model"] = model
    if effort is not None:
        fields["launch_effort"] = effort
    return update(conn, iid, **fields) if fields else False


def launch_preset_label(row):
    """판에 정한 값의 표시 글 — `opus·high`·`high`·`opus`, 정하지 않았으면 ''(이슈 #1400). 표시 자리(다음 판
    사슬 줄·닫기 `next:` 줄·상세 머리)가 같은 글을 쓴다. 칸이 없는 행(옛 조회)과 조정 이슈도 ''."""
    row = row or {}
    try:
        parts = [row["launch_model"] or "", row["launch_effort"] or ""]
        # 조정 이슈는 말하지 않는다 — 조정자 호출(`issues._coord_launch`)이 판에 정한 값을 안 쓴다.
        if has_coord_tag(row["tags"]):
            return ""
    except (KeyError, IndexError):
        return ""
    return "·".join(p for p in parts if p)


def recent_by_title(conn, title, within_sec=10):
    """같은 제목이 within_sec 안에 이미 담겼으면 그 id, 아니면 None — 빠른등록
    연타 이중 등록의 서버측 최종선.

    피드백이 없던 시절 '담기' 연타가 같은 이슈를 두 번 만들었다(2026-08-14
    실사용). 클라이언트 잠금(ui.SUBMIT_GUARD_JS)이 1차 방어지만 JS 꺼짐·
    뒤로가기 재제출은 남는다. 같은 제목을 일부러 10초 안에 두 번 담는 경우는
    개인 트래커에선 없다고 보고, 창은 연타만 잡게 좁게 둔다.

    조회→INSERT 가 원자적이진 않다 — 동시 POST 2건이면 둘 다 통과할 수 있다.
    클라이언트 잠금과 겹쳐 실제 창은 ms 단위라 수용한다(개인 도구)."""
    title = (title or "").strip()
    if not title:
        return None
    threshold = time.strftime(
        "%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - within_sec))
    # **보관분도 본다**(이슈 #712) — 여기서 가리면 보관한 이슈가 중복
    # 검사에 안 걸려 같은 제목이 한 벌 더 생긴다. 보관은 "안 보인다"이지
    # "없다"가 아니다.
    # `title=?` 는 유니크 필터가 아니다 — 같은 제목의 조각이 있으면 그걸
    # "이미 등록됨"으로 오인해 진짜 이슈를 안 만든다(코드리뷰 Important 2).
    r = conn.execute(
        "SELECT id FROM issue_task WHERE title=? AND created>=? "
        "ORDER BY id DESC LIMIT 1", (title, threshold)).fetchone()
    return r["id"] if r else None


# 보류로 들어가고 나온 사건(이슈 #20018) — detail 은 누가 했는지(`_hold_hand`)다. `update` 가 상태가 정말 바뀔 때만 남긴다(병합 해제가
# 되살린 보류도 이 길이다). 팀 받기는 행위자를 몰라 안 남긴다. 마지막 것이 `hold_on` 이면 사람이 세운 보류로 읽힌다
# (`pan_ledger.wait_hold_is_ours`·`batch._decision_hold_is_ours`) — 기계는 보류를 쓰지 않는다.
HOLD_ON_EV, HOLD_OFF_EV = "hold_on", "hold_off"


def _hold_hand():
    """지금 이 쓰기의 손 — 「사람」(화면, 또는 세션 칸이 빈 CLI)·「세션 <id8>」(`bin/console post` 는 번호가 없어 「세션」)·「관제소 <출처>」."""
    import auth  # 지연 import — auth 가 tracker 를 싣는다
    kind, _detail, session = _src_now()
    if kind == "session" or (kind in ("web", "cli") and (session or auth.session_caller())):
        return f"세션 {session}".rstrip()
    return "사람" if kind in ("web", "cli") else f"관제소 {kind}"


def released_state(conn, iid):
    """사람이 보류를 「열림으로」 풀 때 갈 상태(이슈 #20018) — 회차가 있었으면 진행, 없으면 열림. 돌던 이슈를 열림으로 풀면 담당이
    클로드일 때 승인 대기열이 새 일감처럼 집는다."""
    return "doing" if sessions_for(conn, iid) else "open"


def _stored(conn, iid, column):
    """이슈 행에 지금 있는 발사 옵션 값(`launch_model`·`launch_effort`), 없는 이슈면 None. 그대로 돌아온 저장값은 `update` 가 다시 검사하지
    않는다(이슈 #20632) — 구동기 플러그인이 꺼졌거나 목록을 못 내는 동안에도 다른 칸을 저장할 수 있어야 한다."""
    row = conn.execute(f"SELECT {column} FROM issue WHERE id=?", (iid,)).fetchone()
    return row[0] if row else None


def update(conn, iid, *, expect=None, commit=True, **fields):
    """_EDITABLE 안의 필드만 고친다. 허용 목록 밖 값이면 아무것도 안 바꾸고 False.

    **빈 제목은 저장하지 않고 그 키만 버린다**(나머지 필드는 저장된다). 이유가
    비대칭이라 적어 둔다: `create` 는 빈 제목을 거부하면 그만이지만, update 는
    전부-또는-전무라 여기서 False 로 되돌리면 사용자가 같이 고친 본문·상태·마감까지
    통째로 잃는다. 제목은 이 트래커의 유일한 식별 정보이고 이전 값을 어디에도
    보관하지 않으므로, 지우는 것보다 유지하는 쪽이 사용자 의도에 가깝다.
    '왜 제목이 그대로인지'는 호출자(issues.handle_update)가 화면으로 알린다.

    **`expect` 는 조건부 쓰기다**(이슈 #914 최종 리뷰 I-1·I-2). `{"owner": …, "state": …}` 의
    짝을 마지막 `UPDATE … WHERE id=?` 에 `AND 칸=?` 으로 붙인다(키는 `_EXPECT_KEYS` 둘뿐이고
    그 밖은 ValueError). 행이 그 값이 아니면(그새 남이 바꿨다) 이 호출의 문장을 전부
    되돌리고(`rollback` — 상태 전이의 잠금 선점 `updated` 쓰기까지) False 다. 이벤트·보관
    날짜 정리도 없고 행은 `updated` 까지 그대로다. 되돌림이 이 호출의 문장만 지워야 하므로
    호출자가 이미 트랜잭션을 연 채로(`conn.in_transaction`) 부르면 ValueError 다. 승인 대기열
    발사의 선점(`issues.launch_ready_now`)과 관리인 승인·닫기(`steward._do_launch`·
    `_do_close`)가 쓴다.

    `commit=False` 면 끝에서 커밋하지 않는다 — 여러 쓰기를 한 트랜잭션으로 묶는 호출자가
    커밋하거나 되돌린다. 명시 `BEGIN` 을 안 쓰는 이유는 아래 잠금 선점 주석과 같다(이미
    트랜잭션을 쥔 호출자에서 예외가 된다) — 파이썬 sqlite3 가 첫 쓰기 앞에 여는 암묵
    트랜잭션을 그대로 쓴다. 둘 다 안 주면 종전 동작 그대로다."""
    if expect is not None:
        if not isinstance(expect, dict) or set(expect) - set(_EXPECT_KEYS):
            raise ValueError(f"update 의 expect 는 {_EXPECT_KEYS} 칸의 dict 다: {expect!r}")
        if conn.in_transaction:
            raise ValueError("update(expect=…) 는 열린 트랜잭션 안에서 부르지 않는다 — "
                             "조건이 어긋나 되돌릴 때 호출자의 쓰기까지 지운다")
    if fields.get("kind") in KINDS:
        # 일반 대화와 이슈를 오가는 길은 `plainchat` 의 바꾸기와 되돌리기뿐이다(이슈 #20544) — 묵은 편집 폼이 이슈가 된 대화를 다시 목록에서
        # 지우거나, 종류를 안 실은 폼(`normal` 로 읽힌다)이 대화를 바꾼 때도 없이 이슈로 만들지 않게 그 칸만 흘린다. 루프보다 먼저 빼야 아래
        # 크기 칸의 판정도 남는 종류로 한다.
        r = conn.execute("SELECT kind FROM issue WHERE id=?", (iid,)).fetchone()
        if r is not None and (r["kind"] == CHAT_KIND) != (fields["kind"] == CHAT_KIND):
            del fields["kind"]
    sets, vals = [], []
    for k, v in fields.items():
        if k not in _EDITABLE:
            continue
        if k == "state" and v not in STATES:
            return False
        if k == "prio" and v not in PRIOS:
            return False
        if k == "kind" and v not in KINDS:
            return False
        if k == "size" and v and v not in SIZES:
            return False
        if k == "owner" and v not in OWNERS:
            return False
        if k == "launch_model" and v and not driver.model_ok(v) and v != _stored(conn, iid, k):
            # 판에 정한 발사 옵션(이슈 #1400) — 원격 셸 인자가 되는 값이라 정본 목록(CLI 계약) 밖은 거절이다.
            # 「-」(설정의 「지정 안 함」)도 받지 않는다 — 판에 적는 값은 실제 모델 이름이고, 지우기는 빈 값이다.
            return False
        if k == "launch_effort" and v and not driver.effort_ok(v) and v != _stored(conn, iid, k):
            return False
        if k == "launch_mode" and v != "":
            import defaults  # 함수 안 — defaults 가 tracker 를 싣는다
            if v not in defaults.SESSION_MODES:
                return False
        if k == "end_kind" and v and v not in END_KINDS:
            # size 게이트와 같은 모양 — 빈 값은 통과시킨다(대부분의 update
            # 호출은 end_kind 를 아예 안 건드린다). handle_close_api 의 게이트가
            # 이미 값을 걸렀으므로 실제 전이 경로는 빈 값을 여기로 안 보낸다 —
            # 이 줄은 `bin/issue set` 류 우회를 막는 방어선이다(owner 게이트
            # 주석과 같은 이유).
            return False
        if k == "sessions":
            # 양의 정수 또는 빈 값(NULL=해제). 폼 문자열·정수 둘 다 받는다.
            if v in (None, ""):
                v = None
            else:
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    return False
                if v < 1:
                    return False
        if k == "maint":
            # 폼 체크박스('1'/'')·정수 둘 다 받는다 — 값 도메인은 0/1 뿐.
            v = 1 if v in (1, "1", True, "on") else 0
        if k == "support_url":
            v = (v or "").strip()
            if v and not SUPPORT_URL_RE.match(v):
                return False
        if k == "assignee":
            # 담당자 GitHub 아이디(이슈 #2294 판 B 2.4) — 빈 값이 「담당 없음」이고 칸이 NOT NULL 이다.
            v = str(v or "").strip()
        if k == "title" and not (v or "").strip():
            continue                   # 빈 제목만 버린다 — 다른 필드는 살린다
        if k == "title":
            v = v.strip()
        if k == "tags":
            v = norm_tags(v)
        if k in ("due", "today_on", "promised") and not v:
            v = None
        if k == "size" and not v:
            # 크기 게이트의 짝(이슈 #703) — create 가 빈 size 를 막아도 update 가
            # 열려 있으면 판정된 이슈를 수정 폼에서 비울 수 있다. 판정 큐에 든
            # 행(kind 가 HIDDEN_KINDS 밖)은 크기를 잃지 않는다. 거절이 아니라 그 필드만
            # 흘리는 이유는 부분 갱신 계약이다 — 제목을 고치려던 요청이 크기
            # 칸 때문에 통째로 실패하면 안 된다.
            #
            # kind 도 같은 호출로 바뀌는 중이면(편집 폼이 그렇다) 그 새 값을
            # 본다 — 이 UPDATE 가 끝난 뒤의 kind 가 기준이다. 이 호출이 kind
            # 를 안 건드리면 지금 저장된 값을 읽는다.
            new_kind = fields.get("kind")
            if new_kind is None:
                r = conn.execute("SELECT kind FROM issue WHERE id=?",
                                 (iid,)).fetchone()
                new_kind = r["kind"] if r else None
            if new_kind not in HIDDEN_KINDS:
                continue            # 판정 큐 행은 크기 칸만 흘린다(no-op)
            v = None                # 조각·일반 대화는 비움 허용
        sets.append(f"{k}=?")          # k 는 _EDITABLE 상수에서만 온다
        vals.append(v)
    if not sets:
        return False
    # owner_hint 쓰기 계획 — None(안 건드림) · ""(지움) · "claude"(제안 세움).
    # **_EDITABLE 루프 뒤에 직접 sets/vals 에 얹는 이유**: owner_hint 는
    # _EDITABLE 에 없다(위 주석) — 루프를 안 타므로 fields 딕셔너리에 값을
    # 심는 것만으로는 SQL 에 안 실린다. 이미 위 `owner_hint=?` 지우기 줄이
    # 이 방식을 쓰고 있었다(같은 자리에 합친다).
    owner_hint_write = None
    if fields.get("owner") == "claude" and src_kind_now() not in OWNER_GATE_OPEN:
        # owner 게이트(이슈 #703 spec §6.1.2 · §14 불변식) — create 와 같다.
        # `bin/issue set --owner claude` 가 타는 handle_api_update 우회를
        # 여기서 막는다: CLI 파서에만 걸면 이 경로가 뚫린 채로 남는다.
        #
        # **이미 사람이 판정한 행은 건드리지 않는다**(수리 라운드 1 — 컨트롤러가
        # 실측 재현: owner='me' 판정 뒤 `--owner claude` 를 보내면 옛 코드는
        # owner=''+hint='claude' 로 덮어써 그 판정을 지우고 이슈를 판정 큐에
        # 되돌렸다). 게이트의 목적은 기계가 사람 판정을 **만들어내는** 것을
        # 막는 것이지, 이미 있는 사람 판정을 **지우는** 것까지 허용하면 안
        # 된다 — 앞은 큐가 걸러 주지만 뒤는 아무 데도 안 남고 사람이 이미 한
        # 일이 조용히 증발한다. `set_owner_hint`가 이미 `owner!=''` 를 거절
        # 하는 것과 같은 규칙을, 여기서도 따른다.
        cur = conn.execute("SELECT owner FROM issue WHERE id=?",
                           (iid,)).fetchone()
        if cur and cur["owner"]:
            # 이미 판정됨(me 든 claude 든) — owner 필드 자체를 이번 갱신에서
            # 뺀다. size 의 부분 갱신 계약(tracker.py 위 주석 "판정 큐 행은
            # 크기 칸만 흘린다")과 같은 field-level no-op 이다 — 같은 호출에
            # 실린 다른 필드는 그대로 적용된다.
            for i, s in enumerate(sets):
                if s == "owner=?":
                    del sets[i]
                    del vals[i]
                    break
        else:
            # 미판정 — 기존 동작 그대로 제안으로 접는다. 위 루프가 이미 원래
            # fields["owner"]="claude" 값으로 sets 에 "owner=?"/"claude" 를
            # 담았다 — 그 값을 여기서 ""로 되짚는다.(루프를 다시 돌리지 않는
            # 이유: _EDITABLE 필터·sessions/support_url 등 다른 필드의
            # 부수효과를 두 번 태우면 안 된다.)
            for i, s in enumerate(sets):
                if s == "owner=?":
                    vals[i] = ""
            owner_hint_write = "claude"
    elif fields.get("owner"):
        # 비어 있지 않은 owner 저장 — 처리 주체가 확정됐으니 대기 중이던 분류
        # 제안(owner_hint)을 함께 지운다. owner='' 저장은 여기 안 걸린다 —
        # 편집폼이 '미정 그대로' 제출해도 대기 중이던 제안이 사라지면 안 된다.
        owner_hint_write = ""
    if owner_hint_write is not None:
        sets.append("owner_hint=?")
        vals.append(owner_hint_write)
    if "owner=?" in sets:
        # 사람 칸(팀 콘솔 P3) — 담당이 **바뀔 때만** 담당 사람을 다시 정한다. 편집 폼은 현재 담당을 그대로
        # 되보내므로, 같은 값 저장이 남의 담당을 가로채면 안 된다. `"me"` 가 되면 누른 사람, 아니면 NULL.
        new_owner = vals[sets.index("owner=?")]
        cur_o = conn.execute("SELECT owner, owner_user FROM issue WHERE id=?", (iid,)).fetchone()
        if cur_o is not None and cur_o["owner"] != new_owner:
            new_user = src_user_now() if new_owner == "me" else None
            if new_user is not None or cur_o["owner_user"] is not None:
                sets.append("owner_user=?")
                vals.append(new_user)
        if (cur_o is not None and cur_o["owner"] != new_owner and new_owner in ("me", "claude")
                and "assignee=?" not in sets):
            # 맡는 방식 → 담당(이슈 #2294 판 C 3.9) — 사람이 화면 폼·사람 터미널에서 맡는 방식을 정하면, 팀 이슈의
            # 담당이 비었을 때 그 사람(`team.login`)이 담당이 된다. 사람인지는 출처 값이 아니라 입구 표지로 가른다.
            # 합류 안 했으면 `teamsync` 를 싣지 않는다.
            ts = teamsync_for_issue(conn, iid) if in_manual() else None
            if ts is not None:
                me = ts.login(conn)
                cur_a = conn.execute("SELECT assignee FROM issue WHERE id=?", (iid,)).fetchone()
                if me and cur_a is not None and not cur_a["assignee"]:
                    sets.append("assignee=?")
                    vals.append(me)
    if not sets:
        # 위 owner 필드-단위 no-op 이 이 호출의 유일한 변경 요청이었을 때만
        # 여기 닿는다(그 밖의 경로는 이 시점 이전에 이미 최소 1개를 채운다) —
        # "바꿀 것이 없다"는 최초 게이트(위 `if not sets: return False`)와
        # 같은 계약으로 접는다.
        return False
    prev_state = None
    if "state" in fields:
        # 세션 이벤트(close·reopen) 판정은 이전 상태가 있어야 한다 — sets
        # 조립 앞에서 읽는다.
        #
        # **읽기 전에 쓰기 잠금을 선점한다**(이슈 #62 2항). 맨 SELECT 로 읽으면
        # SELECT↔UPDATE 사이에 남이 상태를 바꿔 감사 기록이 상태와 모순한다:
        # 세션이 `state=done` 으로 닫는 사이 사람이 상세 편집을 저장하면(그 폼은
        # 읽은 state 를 그대로 되돌려 쓴다) 최종 상태는 open 인데 피드엔 그것을
        # 설명하는 reopen 없는 close 1행이 남고, 그 행이 하필 (옛 오늘 화면) "최근
        # 끝남" 절에 열린 이슈로 뜬다. `updated` 한 컬럼을 먼저 써 두면 커밋
        # 전까지 남이 이 행을 못 바꾸므로 그 창이 닫힌다.
        #
        # 고쳐지는 것은 **기록**이지 동시 저장 자체가 아니다 — 낡은 편집 폼은
        # 여전히 남의 close 를 되돌릴 수 있다. 다만 이제 그 되돌림이 prev_state
        # ='done' 을 보고 reopen 행을 남기므로, 피드가 상태와 어긋나지 않는다.
        #
        # 값이 싼 이유: `update()` 는 이 지점을 지나면 `sets` 에 `updated=?` 가
        # 반드시 붙어 **어차피 writer** 다(락 획득 횟수는 그대로 1회, 몇 마이크로초
        # 앞당겨질 뿐). 명시 `BEGIN IMMEDIATE` 를 쓰지 않는 이유도 여기 있다 —
        # 그건 이미 트랜잭션을 쥔 호출자에서 예외가 된다.
        conn.execute("UPDATE issue SET updated=? WHERE id=?", (_now(), iid))
        r0 = conn.execute("SELECT state FROM issue WHERE id=?", (iid,)).fetchone()
        prev_state = r0["state"] if r0 else None
        # 완료 시각은 상태를 바꿀 때만 손댄다 — 제목만 고쳤는데 완료 시각이
        # 갱신되면 "언제 끝났나"가 거짓말이 된다.
        sets.append("done_at=?")
        vals.append(_now() if fields["state"] == "done" else None)
        if fields["state"] != "done":
            # 종료 유형도 done_at 과 같은 조건으로 지운다(이슈 #703 수리
            # 라운드 1 — 컨트롤러가 실측 재현: 절단으로 닫힌 이슈를 재오픈해도
            # end_kind='절단' 이 그대로 남아, open 인데 종료 뱃지가 뜨는 모순이
            # 생겼다). done_at 과 달리 end_kind 는 _EDITABLE 필드라 위 루프가
            # 이미 sets 에 값을 담아 뒀을 수 있지만(handle_close_api 가 done
            # 전이와 함께 넘기는 정상 경로), 그 경로는 이 조건(!= done)에 안
            # 걸리니 이 줄이 그 값을 지우지 않는다 — 여기는 오직 done 이 아닌
            # 상태로 갈 때만 닿는다. SQLite 는 `SET x=?, x=?` 에서 나중 값이
            # 이긴다(Task 3 실측) — 혹시 같은 호출이 두 필드를 같이 보내도
            # (지금은 아무 호출자도 안 그런다) 이 방어값이 이긴다.
            sets.append("end_kind=?")
            vals.append("")
        if fields["state"] == "doing":
            # 착수 실측(이슈 #49) — **첫** doing 전이만 박제한다. COALESCE 라
            # 재전이(hold↔doing 왕복)가 원래 착수 시각을 덮지 않고, 이전
            # 상태를 읽지 않아 update 가 writer 로 한 번 더 들르지 않는다.
            sets.append("started_at=COALESCE(started_at,?)")
            vals.append(_now())
        if fields["state"] == "done":
            # 완료 전이는 rank 도 지운다 — 남겨 두면 안 보이다가 재열림 때
            # 낡은 손순서로 랭크 블록 한가운데 부활한다(리뷰 I1, 재현됨:
            # 남은 이슈들을 재랭크한 뒤라 동점 rank 로 끼어든다). 재열림
            # 이슈는 미랭크 블록(자동 정렬)으로 예측 가능하게 착지한다.
            sets.append("rank=?")
            vals.append(None)
            if prev_state != "done":
                # 장부 없는 예약도 같은 까닭으로 비운다(이슈 #20018) — 몇 달 뒤 다시 연 이슈가 옛 날짜로 뜨면 안 된다.
                sets.append("resv_at='', resv_cond='', resv_woke=''")
                # 다시 챙길 날도 비운다(이슈 #20147 규칙 너) — 닫힌 이슈에 날짜가 남으면 「최근 끝남」에서 숨고, 다시 연 이슈가 옛
                # 날짜로 챙길 차례에 서면 안 된다. 그냥 보관(wait_since='')의 날짜는 지금처럼 남긴다. 되살리기는 닫기 취소와 합치기
                # 풀기가 `recheck_restore` 로 한다.
                sets.append(recheck.CLOSE_CLEAR_SQL)
                # 재개 대기 표식 여섯과 손 발사 표식(`WAIT_TAGS_DROPPED_ON_DONE` — 결정 재개
                # `wait:decision`·push 재개 `wait:push`·머지 재개
                # `wait:merge`·판 밖 발사 대기 `wait:slot`·계정 여유 대기 `wait:acct`(이슈 #20259)·
                # 다른 PC 대기 `wait:pc`(이슈 #20676), 띄우지 말라는
                # `hold:no-launch` 는 이슈 #1481)은 완료 전이에서
                # 뗀다(이슈 #580 설계서 4.3 셋째, push·머지는 이슈 #759,
                # 판 밖 발사 대기는 이슈 #768) — 닫혔다가 다시 열린 이슈의
                # 옛 표식이 몇 달 뒤 발사를 부르면 안 된다. push·머지 재개는
                # `done` 만 거르고 태그로 대상을 고르므로
                # (`batch.push_waiters`·`batch.merge_waiters`), 남겨 두면 다시
                # 열리는 순간 다음 push·머지가 그 이슈에 세션을 띄운다. 같은
                # 태그가 여러 번 있어도 모두 뗀다. 같은 호출이 태그도 쓰면
                # (편집 폼) 그 값에서 뗀다. done→done 재호출은 전이가 아니라
                # 건드리지 않는다.
                if "tags=?" in sets:
                    k = sets.index("tags=?")
                    vals[k] = ",".join(t for t in vals[k].split(",")
                                       if t not in WAIT_TAGS_DROPPED_ON_DONE)
                else:
                    # 잠금은 위 `updated` 쓰기가 이미 쥐었다 — 읽고 쓰는 사이에
                    # 남이 태그를 못 바꾼다. 위 `SELECT state` 문구에 칸을
                    # 더하지 마라: `tests/test_tracker.py` 의 잠금 그물이 그
                    # 접두(`SELECT state FROM issue`)로 읽는 순간을 잡는다.
                    r1 = conn.execute("SELECT tags FROM issue WHERE id=?",
                                      (iid,)).fetchone()
                    cur_tags = (r1["tags"] or "") if r1 else ""
                    if set(cur_tags.split(",")) & set(WAIT_TAGS_DROPPED_ON_DONE):
                        sets.append("tags=?")
                        vals.append(",".join(
                            t for t in cur_tags.split(",")
                            if t not in WAIT_TAGS_DROPPED_ON_DONE))
    sets.append("updated=?")
    vals.append(_now())
    vals.append(iid)
    where = "id=?"
    for k in (_EXPECT_KEYS if expect else ()):
        if k in expect:
            where += f" AND {k}=?"      # k 는 _EXPECT_KEYS 상수에서만 온다
            vals.append(expect[k])
    cur = conn.execute(f"UPDATE issue SET {','.join(sets)} WHERE {where}", vals)
    if expect is not None and cur.rowcount == 0:
        # 조건이 어긋났다 — 이 호출이 연 트랜잭션을 통째로 되돌린다(위 잠금 선점의
        # `updated` 쓰기 포함). 진입 때 열린 트랜잭션이 없었으니 지워지는 것은 이 호출의
        # 문장뿐이다.
        conn.rollback()
        return False
    if cur.rowcount > 0:
        # 사람이 이 이슈에 손을 댔다(이슈 #712) — **이미 지난** 보관 날짜만
        # 지운다. 비대칭의 근거는 `_clear_returned_archive` 주석에 한 곳으로
        # 모아 뒀다. 이 자리인 이유: `archived_until` 은 `_EDITABLE` 이 아니라
        # (그러면 `archive()` 의 검증이 우회된다) 위 루프가 손댈 수 없고,
        # 아무것도 안 바뀐 호출(rowcount 0·`sets` 없음)이 이 한 줄 때문에
        # writer 가 되면 안 된다. 로그는 안 남긴다 — `update()` 는 로그를 한
        # 줄도 안 남긴다.
        _clear_returned_archive(conn, iid)
    # 세션 이벤트(스펙 2026-08-17 C) — 실제 전이가 있을 때만 남긴다. done→done
    # 재시도(멱등)는 prev_state == fields["state"] 라 아무것도 안 남는다.
    if cur.rowcount > 0 and "state" in fields and prev_state != fields["state"]:
        if fields["state"] == "done":
            _event(conn, "close", iid)
            press_forget(conn, iid, commit=False)
        elif prev_state == "done":
            _event(conn, "reopen", iid)
            # 매주 하는 일은 다시 열면 기한을 오늘부터 센다(이슈 #20152 판 3, 계획이 정한 것 2·3). 모든 다시 열기
            # 길(판·정보 면·CLI)이 여기를 지난다 — 판단 32. 같은 호출이 기한도 보냈으면 사람 값이 이긴다.
            rep = repeat_get(conn, iid)
            if rep is not None and "due" not in fields:
                due = mineweek.reopen_due(rep["days"], _dt.date.fromisoformat(today_str()))
                conn.execute("UPDATE issue SET due=? WHERE id=?", (due.isoformat(), iid))
        if "hold" in (prev_state, fields["state"]):
            _event(conn, HOLD_ON_EV if fields["state"] == "hold" else HOLD_OFF_EV, iid, detail=_hold_hand())
    if commit:
        conn.commit()
    return cur.rowcount > 0


def set_owner_hint(conn, iid, hint="claude"):
    """분류 제안 저장(이슈 #200) — 성공은 None, 거절은 사유 문자열(set_parent 와
    같은 None/str 계약). 거절: 없는 이슈 · 완료된 이슈(state='done') · 이미
    owner 가 정해진 이슈(owner != '', 이미 분류됨). `owner=?` 가 아니라
    `owner_hint=?` 만 쓴다 — 확정이 아니라 제안이다. `updated` 컬럼은 건드리지
    않는다(로봇 제안이 신선도(is_stale) 판정을 리셋하면 안 된다). 같은 값
    재호출도 성공(멱등)."""
    if hint not in HINTS:
        # 허용 목록 밖은 저장하지 않는다(이슈 #710) — 이 칸은 판정 칸의
        # 라디오 preselect 로 곧장 읽히므로, 목록 밖 값이 들어가면 세 갈래
        # 중 아무것도 안 찍힌 채 "제안 있음" 알약만 뜨는 유령이 된다.
        return f"모르는 제안 값이다: {hint!r}"
    row = get(conn, iid)
    if row is None:
        return "없는 이슈다"
    if row["state"] == "done":
        return "완료된 이슈다"
    if row["owner"] != "":
        return "이미 처리 주체가 정해졌다"
    conn.execute("UPDATE issue SET owner_hint=? WHERE id=?", (hint, iid))
    conn.commit()
    return None


def add_issue_tag(conn, iid, tag, *, commit=True):
    """태그 하나를 조건부로 붙인다 — 붙였으면 True(이슈 #580). `commit=False` 면 부르는 쪽 트랜잭션에 든다(`claim_issue_tag` 도 같다).

    이미 있거나 이슈가 `done` 이면 아무것도 안 바꾸고 False 다. 비교는 `instr`
    로 쉼표까지 끼운 태그 전체를 본다 — `LIKE` 는 ASCII 대소문자를 안 가리고
    `_`·`%` 를 와일드카드로 읽어 남의 태그를 잡는다. `updated` 칸은 건드리지
    않는다(`set_owner_hint` 와 같은 이유 — 표식 되살림 같은 기계 쓰기가 정체
    진단을 속이면 안 된다)."""
    cur = conn.execute(
        "UPDATE issue SET tags = CASE WHEN tags = '' THEN ?"
        " ELSE tags || ',' || ? END"
        " WHERE id = ? AND instr(',' || tags || ',', ',' || ? || ',') = 0"
        " AND state <> 'done'", (tag, tag, iid, tag))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def claim_issue_tag(conn, iid, tag, *, commit=True):
    """태그 하나를 조건부로 뗀다 — 뗐으면 True(이슈 #580, 설계서 8.1 선점).

    한 문장짜리 조건부 UPDATE 라 두 연결이 같은 태그를 떼면 한쪽만 1행을
    바꾼다. `update(tags=...)` 로 떼면 둘 다 성공한다(읽고 만든 새 문자열을
    조건 없이 덮는다) — 결정 재개가 같은 이슈에 세션을 두 번 띄우는 길이다.
    `updated` 칸은 안 건드린다(`add_issue_tag` 와 같다)."""
    cur = conn.execute(
        "UPDATE issue SET tags = TRIM(REPLACE(',' || tags || ',',"
        " ',' || ? || ',', ','), ',')"
        " WHERE id = ? AND instr(',' || tags || ',', ',' || ? || ',') > 0",
        (tag, iid, tag))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def split_driver_tag(tags):
    """태그 글 → (팀이 함께 쓰는 태그, 구동기 표식). 표식은 이 관제소의 상자가 글을 쓴 이슈라는 뜻이라 팀 서버와 주고받지 않는다 — 가면
    Claude 만 쓰는 동료의 관제소에서 그 이슈의 자동 발사가 선다. 보내는 자리와 받는 자리(`teamapply.apply_issue_row`)가 이것을 지난다."""
    parts = norm_tags(tags).split(",")
    mine = [t for t in parts if t.startswith(DRIVER_TAG_PREFIX)]
    return ",".join(t for t in parts if t not in mine), ",".join(mine)


def pin_driver(conn, iid, name):
    """표식 `driver:<이름>` 을 단다(이슈 #20637). `add_issue_tag` 와 달리 닫힌 이슈에도 단다 — 닫힌 뒤 쓴 글도 다시 열리면 다음 회차의
    지시문이 된다."""
    tag = DRIVER_TAG_PREFIX + name
    conn.execute("UPDATE issue SET tags = CASE WHEN COALESCE(tags,'') = '' THEN ? ELSE tags || ',' || ? END"
                 " WHERE id = ? AND instr(',' || COALESCE(tags,'') || ',', ',' || ? || ',') = 0", (tag, tag, iid, tag))
    conn.commit()


def unpin_driver(conn, iid, *, commit=True):
    """구동기 표식을 뗀다 — 뗐으면 True. 사람이 그 이슈를 다른 구동기로 띄웠다."""
    row = conn.execute("SELECT tags FROM issue WHERE id=?", (iid,)).fetchone()
    return any([claim_issue_tag(conn, iid, t, commit=commit) for t in ((row["tags"] if row else "") or "").split(",")
                if t.startswith(DRIVER_TAG_PREFIX)])


def rename_issue_tag(conn, old, new):
    """모든 이슈(닫힌 것 포함)에서 태그 `old` 를 `new` 로 바꾼다 — 바꾼 행 수(이슈 #939 이름 바꾸기).

    `new` 가 이미 있는 행은 `old` 만 뗀다(태그는 집합이다 — `norm_tags`). `updated` 칸은 안
    건드린다(`add_issue_tag` 와 같다 — 기계 쓰기가 정체 진단을 속이면 안 된다)."""
    has = "instr(',' || tags || ',', ',' || ? || ',') > 0"
    a = conn.execute(
        "UPDATE issue SET tags = TRIM(REPLACE(',' || tags || ',', ',' || ? || ',', ','), ',')"
        f" WHERE {has} AND {has}", (old, old, new)).rowcount
    b = conn.execute(
        "UPDATE issue SET tags = TRIM(REPLACE(',' || tags || ',', ',' || ? || ',',"
        f" ',' || ? || ','), ',') WHERE {has}", (old, new, old)).rowcount
    conn.commit()
    return a + b


class TeamRecordLocked(sqlite3.IntegrityError):
    """팀 이슈의 서버에 간 기록을 지우거나 고치려 했다(이슈 #2294 판 C 3.3) — 서버 API 에 지우기·되돌리기가 없다.

    트리거(`teamschema` 의 `team_g_*`)가 내는 것과 같은 `IntegrityError` 갈래다 — 보상 지우기를 `sqlite3.Error` 로
    삼키는 자리(`decisions._undo_decision`·`sessionchat._drop`)가 지금처럼 삼키고, 화면 핸들러는 이 이름으로 먼저
    잡아 400 을 낸다. 거절은 쓰기 전에 오므로 트랜잭션을 열지 않는다."""

    def __init__(self, msg=teamschema.GUARD_MSG):
        super().__init__(msg)


def _row_no(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def team_lock_check(conn, iid):
    """`iid` 기록의 잠김 판정 술어 `(table="issue", row_id=None) -> bool` — 연결을 닫은 뒤 그리는 화면용.
    뜻은 `team_locked` 와 같고, 번호대는 여기서 한 번만 읽는다. 합류 안 한 DB·서버 DB 는 늘 거짓이다."""
    ranges = teamrange.ranges_of(conn)
    team = ranges is not None and teamrange.in_range(ranges, "issue", _row_no(iid))

    def locked(table="issue", row_id=None):
        return team and (row_id is None or teamrange.in_range(ranges, table, _row_no(row_id)))
    return locked


def team_locked(conn, table, iid, row_id=None):
    """합류했고 `iid` 가 팀 번호대이고 (`row_id` 가 None 이거나 `table` 의 서버 번호대)면 참 — 임시 행(아직 서버에
    안 간 번호)과 개인 이슈는 거짓이다."""
    return team_lock_check(conn, iid)(table, row_id)


def refuse_team_locked(conn, table, iid, row_id=None):
    """`team_locked` 면 `TeamRecordLocked` — 지우기·고치기 함수의 맨 앞 첫 그물(두 번째는 트리거)."""
    if team_locked(conn, table, iid, row_id):
        raise TeamRecordLocked()


def delete(conn, iid):
    """이슈 한 건 + 딸린 리포트·첨부 **행**. 리포트·첨부 파일은 호출자
    (issues.handle_delete → issue_report/issue_file.delete_all_files)가 지운다 —
    이 모듈은 파일을 만지지 않는다(DB 전용).

    리포트를 함께 지우는 이유는 **파일이 딸려 있어서**고, 결정 행
    (`issue_decision`, 이슈 #404)을 함께 지우는 이유는 **화면에 유령으로
    보여서**다(안 지우면 `/decisions`·홈 배지가 삭제된 이슈를 "이슈 #N"
    404 링크로 영원히 낸다) — 이유는 갈려도 결과는 같다. `issue_log`·
    `issue_session`·`issue_commit` 행은 종전대로 남긴다(파일 없음·용량
    무시할 만함 · `issue.id` 는 AUTOINCREMENT 라 재사용이 없어 남은 행이
    새 이슈에 붙지 않는다) — 여기 문장이 이 함수가 지우는 표 전부를
    다룬다는 뜻은 아니다.

    자식의 parent_id 는 NULL 로 푼다(이슈 #30 삭제 가드) — 남겨 두면 사슬
    걷기가 없는 행을 참조하는 고아가 된다. 자식 이슈 자체는 지우지 않는다:
    후속은 부모의 소유물이 아니라 잔여 작업의 정본이다.

    팀 이슈는 지우지 않는다(`TeamRecordLocked`, 이슈 #2294 판 C 3.3)."""
    refuse_team_locked(conn, "issue", iid)
    conn.execute("UPDATE issue SET parent_id=NULL WHERE parent_id=?", (iid,))
    conn.execute("UPDATE issue SET from_id=NULL WHERE from_id=?", (iid,))   # 이슈 #20134 — 지운 이슈를 처음 쪽으로 둔 이어짐은 푼다
    # 요건을 지우면 거기 묶였던 이슈는 요건 없는 이슈로 돌아간다(이슈 #1556) — 없는 번호를 가리키는 고아를 안 남긴다.
    conn.execute("UPDATE issue SET req_id=NULL WHERE req_id=?", (iid,))
    conn.execute("DELETE FROM issue_report WHERE issue_id=?", (iid,))
    conn.execute("DELETE FROM issue_file WHERE issue_id=?", (iid,))
    conn.execute("DELETE FROM issue_milestone WHERE issue_id=?", (iid,))
    # 통화 기록(이슈 #20871) — 오간 말의 글이라 이슈와 함께 지운다
    conn.execute("DELETE FROM issue_call_line WHERE call_id IN (SELECT id FROM issue_call WHERE issue_id=?)", (iid,))
    conn.execute("DELETE FROM issue_call WHERE issue_id=?", (iid,))
    # 결정 행(이슈 #404) — 안 지우면 삭제된 이슈의 결정이 `/decisions`
    # 대기함·`open_decision_counts` 배지에 "이슈 #N" 링크(404)로 영원히
    # 뜬다. `issue_log`·`issue_session`·`issue_commit` 과 달리 파일이 딸린
    # `issue_report` 와 같은 급으로 지운다 — 남으면 화면에 유령이 보인다는
    # 점이 다르다(최종 리뷰 finding 5, backfill 의 고아→expired 는 백필이
    # 스스로 만든 행만 다뤄 이 자리를 못 대신한다).
    conn.execute("DELETE FROM issue_decision WHERE issue_id=?", (iid,))
    conn.execute("DELETE FROM launch_ok WHERE did IN (SELECT did FROM launch_ask WHERE issue_id=?)", (iid,))   # 띄우기 승인은 띄울 이슈에 있다
    for table in ("launch_ask", "launch_ok"):                               # 그 결정에 매인 승인(이슈 #20611)
        conn.execute(f"DELETE FROM {table} WHERE issue_id=?", (iid,))
    conn.execute("DELETE FROM secret_ask WHERE issue_id=?", (iid,))        # 남은 값은 `secretask.sweep` 이 지운다(이슈 #20726)
    conn.execute("DELETE FROM settled WHERE issue_id=?", (iid,))           # 묻지 않고 정한 기록(이슈 #20794)
    conn.execute("UPDATE settled SET made_issue=NULL WHERE made_issue=?", (iid,))
    conn.execute("DELETE FROM said_mark WHERE issue_id=?", (iid,))         # 사람 말의 처리(이슈 #20836)
    conn.execute("UPDATE said_mark SET to_issue=NULL WHERE to_issue=?", (iid,))
    conn.execute("DELETE FROM pair_seen WHERE issue_id=?", (iid,))         # 답을 본 것(이슈 #20883)
    conn.execute("DELETE FROM plain_chat WHERE issue_id=?", (iid,))        # 일반 대화의 값(이슈 #20544) — 없는 번호를 가리키지 않게
    # 열람 기록(이슈 #1327) — 없는 이슈의 시각은 뜻이 없다
    conn.execute("DELETE FROM issue_seen WHERE issue_id=?", (iid,))
    conn.execute("DELETE FROM share_log WHERE issue_id=?", (iid,))         # 공유로 보낸 기록(이슈 #20652)
    conn.execute("DELETE FROM customer_fix WHERE kind='issue' AND key=?", (str(iid),))   # 고객 연결(이슈 #20796)
    # 매주 반복 줄(이슈 #20152 판 3) — 닫기와 달리 지우기는 줄도 지운다(한 줄 담기 되돌리기 포함). 남으면 작업 키를 쥔 채 남는다
    conn.execute("DELETE FROM issue_repeat WHERE issue_id=?", (iid,))
    # 남긴 dep 행은 id 재사용이 없어도(AUTOINCREMENT) 유령 알약을 그린다.
    conn.execute("DELETE FROM issue_dep WHERE issue_id=? OR dep_id=?",
                 (iid, iid))
    # 무시 기억(이슈 #51)도 함께 — 없는 이슈와의 쌍은 의미가 없고, 남으면
    # scan_dismissed 건수 표시가 유령을 센다.
    conn.execute("DELETE FROM scan_dismiss WHERE a=? OR b=?", (iid, iid))
    # 이 이슈가 **병합 결과**면 병합 기록도 함께 지운다(독립 리뷰 I2) — 안
    # 지우면 사용자가 롤백 대신 삭제 버튼으로 병합 이슈를 지웠을 때 고아
    # 기록이 남아, 원본들의 재병합이 "먼저 그쪽을 롤백해라"로 영구 거절되는데
    # 롤백 입구(그 이슈 상세)는 404 다. 원본 쪽 참조는 merge_rollback 의
    # skip 이 이미 감당하므로 여기선 결과 쪽만 정리한다.
    conn.execute("DELETE FROM issue_merge_src WHERE merge_id IN "
                 "(SELECT id FROM issue_merge WHERE new_issue_id=?)", (iid,))
    conn.execute("DELETE FROM issue_merge WHERE new_issue_id=?", (iid,))
    # 플러그인 표 정리(④, 판 G) — 이슈 행이 아직 보일 때 등록 순으로 부른다. commit 은 여기서
    # 한 번이고, 훅의 예외는 SQL 실패와 같이 삭제를 막는다. 채팅 전달·구독 정리(이슈 #596 최종 리뷰
    # F2)와 달력 연결 일정 정리(이슈 #214)는 google 의 `chat.purge_issue`·`calsync.purge_issue` 로
    # 여기서 돈다.
    for _plugin, hook in ISSUE_DELETE_HOOKS:
        hook(conn, iid)
    cur = conn.execute("DELETE FROM issue WHERE id=?", (iid,))
    conn.commit()
    return cur.rowcount > 0


# ------------------------------------------------- 매주 반복 줄(이슈 #20152 판 3)
#
# 표 `issue_repeat` 의 DAO. 날짜 셈은 `mineweek` 가 하고 여기는 읽고 쓰기만 한다. 줄은 dict 로 돌려준다.
# 닫힌 이슈의 줄도 그대로 돌려준다 — 닫혔는지는 부르는 쪽이 이슈 `state` 로 가린다.

_REPEAT_COLS = ("days", "job", "done", "draft_due", "draft_at")


def repeat_get(conn, iid):
    r = conn.execute("SELECT * FROM issue_repeat WHERE issue_id=?", (int(iid),)).fetchone()
    return dict(r) if r else None


def repeat_map(conn, ids):
    """`{iid: 줄}` — 줄이 있는 이슈만 든다. 한 번 묻는다."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    q = ",".join("?" * len(ids))
    return {r["issue_id"]: dict(r) for r in
            conn.execute(f"SELECT * FROM issue_repeat WHERE issue_id IN ({q})", ids)}


def repeat_put(conn, iid, *, days=None, job=None, done=None, draft_due=None, draft_at=None, commit=True):
    """없으면 만들고 있으면 준 칸(None 아닌 것)만 고친다. 새 줄은 `days` 가 있어야 한다.

    `days` 가 `mineweek.valid` 꼴이 아니면 ValueError. 다른 이슈가 쥔 작업 키를 쓰면 유일 색인이
    `sqlite3.IntegrityError` 를 낸다 — 넘겨받기는 `repeat_take_job` 이 한다."""
    if days is not None and not mineweek.valid(days):
        raise ValueError(f"요일 글자 꼴이 아니다: {days!r}")
    given = {k: v for k, v in zip(_REPEAT_COLS, (days, job, done, draft_due, draft_at)) if v is not None}
    now = _now()
    if repeat_get(conn, iid) is None:
        if days is None:
            raise ValueError("새 반복 줄에는 요일이 있어야 한다")
        cols = list(given) + ["updated"]
        conn.execute(f"INSERT INTO issue_repeat(issue_id,{','.join(cols)}) VALUES (?{',?' * len(cols)})",
                     [int(iid), *given.values(), now])
    else:
        sets = [f"{k}=?" for k in given] + ["updated=?"]       # k 는 _REPEAT_COLS 상수에서만 온다
        conn.execute(f"UPDATE issue_repeat SET {','.join(sets)} WHERE issue_id=?",
                     [*given.values(), now, int(iid)])
    if commit:
        conn.commit()


def repeat_drop(conn, iid, *, commit=True):
    conn.execute("DELETE FROM issue_repeat WHERE issue_id=?", (int(iid),))
    if commit:
        conn.commit()


def repeat_by_job(conn, job):
    """그 작업 키를 쥔 줄(닫힌 이슈의 줄도), 없으면 None. 빈 키는 늘 None."""
    if not job:
        return None
    r = conn.execute("SELECT * FROM issue_repeat WHERE job=?", (job,)).fetchone()
    return dict(r) if r else None


def repeat_take_job(conn, iid, job, *, commit=True):
    """이 이슈의 줄에 작업 키를 쓴다. 열린 다른 이슈가 쥐었으면 그 번호를 돌려주고 아무것도 안 쓴다.

    닫힌(또는 없는) 이슈가 쥐었으면 그쪽 `job` 을 비우고 이 이슈에 쓴 뒤 None. 이 이슈에 줄이 없으면 ValueError."""
    if repeat_get(conn, iid) is None:
        raise ValueError(f"#{iid} 에 반복 줄이 없다")
    held = repeat_by_job(conn, job)
    if held is not None and held["issue_id"] != int(iid):
        st = conn.execute("SELECT state FROM issue WHERE id=?", (held["issue_id"],)).fetchone()
        if st is not None and st["state"] != "done":
            return held["issue_id"]
        conn.execute("UPDATE issue_repeat SET job='', updated=? WHERE issue_id=?", (_now(), held["issue_id"]))
    conn.execute("UPDATE issue_repeat SET job=?, updated=? WHERE issue_id=?", (job or "", _now(), int(iid)))
    if commit:
        conn.commit()
    return None


def repeat_mark_draft(conn, iid, due, at, *, commit=True):
    """이번 차례(`due`)로 초안을 띄웠다는 표식 — 띄우기가 성사됐을 때만 부른다(계획이 정한 것 4)."""
    conn.execute("UPDATE issue_repeat SET draft_due=?, draft_at=?, updated=? WHERE issue_id=?",
                 (due, at, _now(), int(iid)))
    if commit:
        conn.commit()


_FILTER_NUM = re.compile(r"#?(\d+)")


def filter_match(q, title, ids=(), first=None, said=()):
    """이슈 거르기 칸의 판정(이슈 #2344 판단 5·39) — 띄어 쓴 낱말이 **모두** 맞아야 한다. 낱말 하나는 제목에 들었거나
    (대소문자 무시), 번호꼴(`12`·`#12`)이면 `ids` 가운데 하나가 그 숫자로 시작해도 맞는다. `first` 는 행 이슈가 든 일의 처음 이슈
    번호다(이슈 #20134 판단 46) — 번호꼴 낱말이 그 번호와 **같을** 때만(앞자리 아님) 그 일의 이슈가 모두 걸린다. `said` 는 이 행에서 내 글로 맞은 낱말
    모음(`widefind.Said.words_for`) — 번호꼴이 아닌 낱말이 거기 들었으면 제목에 없어도 맞는다(이슈 #20525). 본문은 보지
    않는다 — 본문은 관제소 검색 창(#1409) 몫이다. 빈 글은 모두 맞는다. `list_issues(q=…)` 의 SQL(`_filter_sql`)이 같은 규칙이다."""
    t = (title or "").casefold()
    for w in (q or "").split():
        m = _FILTER_NUM.fullmatch(w)
        if m and any(str(i).startswith(m.group(1)) for i in ids if i is not None):
            continue
        if m and first is not None and str(first) == m.group(1):
            continue
        if not m and w in said:
            continue
        if w.casefold() not in t:
            return False
    return True


def ids_sql(ids):
    """이슈 번호 집합으로 좁히는 SQL 조각 — (`AND …` 조각, 인자). None 은 거르지 않는다(빈 조각). 보는 저장소의 이슈 집합
    (`repos.scope_ids`, 이슈 #20179 판 4 작업 4)을 목록 질의에 건다 — 몇천 개여도 자리표시자 한도에 안 걸리게 JSON 한 덩이로 넘긴다."""
    if ids is None:
        return "", []
    return " AND id IN (SELECT value FROM json_each(?))", [json.dumps(sorted(int(i) for i in ids))]


def _first_num(m):
    """번호꼴 낱말의 처음 이슈 번호 맞춤 열쇠 — 글자 그대로의 번호(int)이고, 앞자리가 0 인 글(`020059`)은 None. `filter_match` 가
    `str(first) == 낱말` 로, 화면(`filterbox.js`)이 글자로 견주는 것과 같게 한다(이슈 #20134 머지 전 리뷰 Minor)."""
    g = m.group(1)
    return int(g) if str(int(g)) == g else None


def _filter_sql(q, conn=None, works=None, said=None):
    """`filter_match` 의 SQL 꼴 — (`AND …` 조각, 인자). 낱말 속 `%`·`_` 는 글자 그대로 찾는다(ESCAPE). `conn` 을 주면 번호꼴 낱말이
    이슈 둘 이상인 일의 처음 이슈 번호일 때 그 일의 구성원도 맞는다(이슈 #20134 판단 46, `filter_match` 의 `first`) — 번호꼴 낱말이
    없으면 일 색인을 읽지 않는다. `works` 는 요청이 이미 지은 일 색인(`workspan.index` 값) — 주면 다시 짓지 않는다(한 요청에 한 번).
    `said` 는 `{낱말: 번호 모음}`(`widefind.Said.words`) — 번호꼴이 아닌 낱말에 번호가 있으면 제목에 없어도 그 번호의 행이 맞는다(이슈 #20525)."""
    sql, args = "", []
    ws = (q or "").split()
    firsts = {}
    nums = [n for n in (_first_num(m) for m in map(_FILTER_NUM.fullmatch, ws) if m) if n is not None]
    if conn is not None and nums:
        import workspan     # 늦은 import — workspan 이 이 모듈을 싣는다
        try:
            firsts = workspan.members_of_first(conn, nums, works=works)
        except Exception as e:  # noqa: BLE001 — 일 색인을 못 읽으면 처음 번호 맞춤만 빠진다(거르기 칸이 죽으면 안 된다)
            workspan.warn("tracker._filter_sql", e)
            firsts = {}
    for w in ws:
        like = "%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        m = _FILTER_NUM.fullmatch(w)
        if m:
            mem = firsts.get(_first_num(m))
            sql += " AND (title LIKE ? ESCAPE '\\' OR CAST(id AS TEXT) LIKE ?" + (
                f" OR id IN ({','.join(str(int(i)) for i in mem)})" if mem else "") + ")"
            args += [like, m.group(1) + "%"]
        else:
            sid = (said or {}).get(w)
            sql += " AND (title LIKE ? ESCAPE '\\'" + (
                f" OR id IN ({','.join(str(int(i)) for i in sorted(sid))})" if sid else "") + ")"
            args.append(like)
    return sql, args


def list_issues(conn, *, state=None, tag=None, q=None, kind=None,
                project=None, owner=None, limit=200, archived=None, owner_user=None, req_only=False,
                team=None, ids=None, works=None, said=None):
    """이슈 목록. `owner_user` 는 「내 것」 거르기의 사람이다(팀 콘솔 P3, 이슈 #1157) — `owner="me"` 일 때만
    걸리고 그 사람의 담당만 남긴다. None(개인 모드·사람 없는 호출)이면 지금처럼 `owner` 만 본다.
    `archived` 는 보관 칸(이슈 #712)을 가르는 축이다 —
    None(기본)·False 는 보관 중인 행을 **가리고**, True 는 보관 중인 행
    **만** 돌려준다(보관함 화면이 이 한 번의 조회로 그린다 — 화면용 두 번째
    쿼리를 따로 만들면 정렬·필터가 두 벌이 된다). 정렬은 어느 쪽이든 같다.
    `req_only` 가 참이면 요건(`is_req=1`)만 남긴다(요건 줄, 이슈 #1556). `team` 은 「팀」 거르기(`mine`·`none`·`others`,
    `team_filter_sql` — 합류하지 않은 DB 에서는 거르지 않는다, 이슈 #2294 판 C). `ids` 는 보는 저장소의 이슈 집합(`ids_sql`, None 은
    거르지 않는다)."""
    sql, args = "SELECT * FROM issue_task WHERE 1=1", []
    isql, iargs = ids_sql(ids)
    sql += isql
    args += iargs
    # 목록은 "무엇을 할까"에 답하는 자리라 보관분이 끼면 미뤄 둔 일이 매번
    # 다시 눈에 든다 — 그러라고 보관한 것이다.
    if archived:
        sql += " AND archived_until IS NOT NULL AND archived_until>?"
        args.append(today_str())
    else:
        clause, day = archive_visible()
        sql += clause
        args.append(day)
    if state:
        sql += " AND state=?"
        args.append(state)
    if project:
        # project 는 key 문자열 — 다중지정(join)이 정본. 없는 key 는 0행.
        sql += (" AND EXISTS(SELECT 1 FROM issue_project ip"
                " JOIN project p ON p.id=ip.project_id"
                " WHERE ip.issue_id=issue_task.id AND p.key=?)")
        args.append(project)
    if kind:
        sql += " AND kind=?"
        args.append(kind)
    if req_only:
        sql += " AND is_req=1"
    if team:
        sql += team_filter_sql(conn, team)
    if owner == "none":
        sql += " AND owner=''"
        if tag != REPAIR_TAG and not q:     # 자동 수리 이슈(이슈 #20277)는 사람이 담당을 정할 일이 아니다 — 찾거나 그 태그로 거르면 나온다
            sql += f" AND (','||tags||',') NOT LIKE '%,{REPAIR_TAG},%'"
    elif owner in ("me", "claude"):
        sql += " AND owner=?"
        args.append(owner)
        if owner == "me" and owner_user is not None:
            # 새 정수 칸이 NULL 이면 「개인 모드의 그 사람」이다(전역 제약, 룰링 R20) — 팀 모드를 기존 DB 에 켜도
            # 옛 `owner='me'` 행은 개인 사람의 「직접」 칩에 남는다. `people` 이 `tracker` 를 import 하므로
            # `people.personal_user` 와 같은 조회를 여기서 한다.
            p = conn.execute("SELECT id FROM user WHERE kind='person' ORDER BY id LIMIT 1").fetchone()
            if p is not None and p["id"] == owner_user:
                sql += " AND (owner_user=? OR owner_user IS NULL)"
            else:
                sql += " AND owner_user=?"
            args.append(owner_user)
    if tag:
        # 양끝에 콤마를 붙여 '알'이 '알파'에 걸리지 않게 한다.
        sql += " AND (','||tags||',') LIKE ?"
        args.append(f"%,{tag},%")
    if q:
        # 거르기 칸(이슈 #2344 판단 5, r1 점검 문항 15) — 번호 앞자리와 제목 낱말, 또 그 낱말이 든 내 글이 간 이슈(`said`, `widefind.load_said`)를 본다. 본문은 검색 창 몫이라 걷었다
        # (옛 `q` 는 제목·본문·번호 일치였다). 규칙은 `filter_match` 와 같다.
        fsql, fargs = _filter_sql(q, conn, works, said)
        sql += fsql
        args += fargs
    sql += _ORDER + " LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def title_search(conn, text, state=None):
    """제목에 `text` 가 든 일 전부, id 순(이슈 #20676, `bin/issue list --title`). 상한도 보관 가림도 없다 — 배치 세션이
    「그 제목의 이슈가 있나」를 물어, 하나라도 빠지면 또 만든다."""
    sql, args = "SELECT * FROM issue_task WHERE title LIKE ? ESCAPE '\\'", [f"%{_like_escape(text)}%"]
    if state:
        sql += " AND state=?"
        args.append(state)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id", args)]


def open_tag_counts(conn, tags):
    """{태그: 열린 이슈 수} — `list_issues(tag=…)` 목록에서 끝난 것을 뺀 수와 같다(보관 중인 것도 빠진다). 목록은 `limit` 에
    잘리므로 수는 여기서 센다(이슈 #20028 결정 36). 질의 하나다(태그 수와 무관)."""
    tags = list(dict.fromkeys(tags))
    if not tags:
        return {}
    clause, day = archive_visible()
    sums = ", ".join(["SUM((','||tags||',') LIKE ?)"] * len(tags))
    r = conn.execute(f"SELECT {sums} FROM issue_task WHERE state<>'done'" + clause,
                     [*(f"%,{t},%" for t in tags), day]).fetchone()
    return {t: int(r[i] or 0) for i, t in enumerate(tags)}


# 만든 순 보기(이슈 #2344 판 2, 판단 8·10·13·32, r1 점검 문항 10·12·13) — 한 번에 받는 행 수와 상태 칸 열쇠. 「보관」은 상태가
# 아니라 기한 칸이다(`open` 이고 `archived_until > 오늘`) — 주소는 `archived=1`, 칸 열쇠는 `arch`. 「예약」(`resv`)도 상태가 아니라
# 사슬 판정이 낸 번호 묶음이다(이슈 #20018) — 부르는 쪽이 `issues.reserved_turns` 로 재어 넘긴다. 「닫힘 · 일 아직」(`pend`, 이슈 #20270)도
# 같은 꼴이다 — 저장된 상태는 `done` 이고, 일이 안 끝난 처음 이슈 묶음을 `workspan.pending_ids` 로 재어 넘긴다.
MADE_PAGE = 100
MADE_STATES = ("doing", "resv", "open", "hold", "pend", "done", "arch")
_MADE_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
# 처리된 순(`order="done"`, #2348 판단 79) — 「처리」는 `closed_daily` 와 같은 세 출처다(닫힘·리포트 사건 `session_event`, 착지한
# 머지 `merge_request.state='merged'` 의 `updated`). 이슈마다 가장 늦은 한 건이 그 이슈의 「마지막 처리」다. 같은 초에 둘이면
# 닫힘 → 머지 → 리포트 차례로 고른다(닫힘이 그 이슈의 끝을 가장 잘 말한다).
PROC_KINDS = ("close", "report", "merge")
_PROC_EV = ("SELECT issue_id, at, kind FROM session_event WHERE kind IN ('close','report') AND issue_id IS NOT NULL"
            " UNION ALL SELECT issue_id, updated AS at, 'merge' AS kind FROM merge_request WHERE state='merged'")
_PROC_LAST = ("SELECT issue_id, at AS pat, kind AS pkind FROM ("
              "SELECT issue_id, at, kind, ROW_NUMBER() OVER (PARTITION BY issue_id ORDER BY at DESC,"
              " CASE kind WHEN 'close' THEN 0 WHEN 'merge' THEN 1 ELSE 2 END) AS rn"
              f" FROM ({_PROC_EV})) WHERE rn=1")


def processed_by_kind(conn, days):
    """{날: {"close": n, "report": n, "merge": n}} — 그날 처리 사건 수를 갈래별로(처리된 순의 날 머리 꼬리, #2348 판단 79).
    정의는 `closed_daily` 그대로다 — 이슈로 접지 않고, 이슈가 지워졌거나 번호가 없는 사건도 센다(세 갈래의 합이 그날
    `closed_daily` 수와 같다). 그 목록에 선 행만이 아니라 그날 전체다. `days` 밖의 날은 싣지 않는다."""
    days = sorted({d for d in days if d and _MADE_DAY.fullmatch(d)})
    out = {d: dict.fromkeys(PROC_KINDS, 0) for d in days}
    if not days:
        return out
    marks = ",".join("?" * len(days))
    for r in conn.execute(
            "SELECT d, k, COUNT(*) AS n FROM ("
            f"  SELECT substr(at,1,10) AS d, kind AS k FROM session_event WHERE kind IN ('close','report')"
            f"   AND substr(at,1,10) IN ({marks})"
            "  UNION ALL"
            f"  SELECT substr(updated,1,10) AS d, 'merge' AS k FROM merge_request WHERE state='merged'"
            f"   AND substr(updated,1,10) IN ({marks})"
            ") GROUP BY d, k", [*days, *days]):
        out[r["d"]][r["k"]] = int(r["n"])
    return out


def _resv_sql(resv):
    """예약 번호 묶음 → 만든 순 조건. 재는 사이 닫힌 이슈는 「끝남」이라 상태를 한 번 더 본다. 번호는 정수로 굳혀 글에 바로 쓴다 —
    한 쿼리의 여러 자리에 서서 인자로 넘기면 차례가 얽힌다."""
    return f"(state<>'done' AND id IN ({','.join(str(int(i)) for i in sorted(resv))}))"


def _pend_sql(pend):
    """닫혔는데 일이 안 끝난 처음 이슈 묶음 → 만든 순 조건(이슈 #20270). 재는 사이 다시 열린 이슈는 빠지게 상태를 한 번 더 본다."""
    return f"(state='done' AND id IN ({','.join(str(int(i)) for i in sorted(pend))}))"


def _promoted_sql(conn):
    """팀으로 올려 봉한 개인 이슈를 빼는 절(이슈 #20404) — 같은 일이 새 팀 번호 행으로 서니 만든 순에도 한 행만 선다. 없으면 빈 글."""
    import donefacts  # 함수 안 — donefacts 는 머리에서 tracker 를 싣지 않지만 순환을 만들지 않게
    old = sorted(donefacts.promoted(conn))
    return (" AND issue_task.id NOT IN (" + ",".join(str(int(i)) for i in old) + ")") if old else ""


def made_rows(conn, *, q="", state=None, archived=False, report=False, frm=None, order="desc",
              offset=0, limit=MADE_PAGE, today=None, resv=(), pend=(), works=None, ids=None, said=None, sent=None):
    """만든 순 일괄 조회 — `issue_task`(조각 뺀 이슈)를 번호 차례(기본 내림, `order="asc"` 오름)로 `limit` 건.

    거르기: `q` 는 `_filter_sql`(번호 앞자리·제목 낱말·내 글 `said`, 본문 안 봄). `state` 는 `doing`·`hold`·`done`·`open`(대기 = `open` 이고
    보관 아님)이고 `archived` 가 참이면 보관(`open` 이고 `archived_until > 오늘`)만 — 둘 다 오면 보관이 이긴다. 둘 다 없으면 「전체」라
    보관까지 든다(만든 순은 「모든 이슈」다 — 상태별의 「전체」와 다르다, 문항 10). `report` 는 리포트 1건 이상. `frm`(`YYYY-MM-DD`)은
    그날과 그 앞(내림) 또는 그날과 그 뒤(오름)에 만든 이슈만 — 꼴이 아니면 무시한다.

    `resv` 는 예약인 이슈 번호(`issues.reserved_turns`)다. `state="resv"` 는 그 묶음만, 진행·대기·보류와 그 칩 수는 그 묶음을 뺀다.
    `pend` 는 닫혔는데 일이 안 끝난 처음 이슈 번호(`workspan.pending_ids`)다. `state="pend"` 는 그 묶음만, 「끝남」과 그 칩 수는 그 묶음을
    뺀다(이슈 #20270) — 그래서 칩 수의 합이 「전체」다. 안 주면 모두 「끝남」이다.

    `ids` 는 보는 저장소의 이슈 집합(`ids_sql`, 이슈 #20179 판 4 작업 4) — `q`·`frm` 처럼 행·날짜·칩 수 모두에 건다. None 은 거르지 않는다.

    오늘은 파이썬에서 받아 바인딩한다(`archive_visible` 과 같은 계약 — 가짜-오늘을 미는 시험이 이 경계도 민다).

    `order="done"` 은 처리된 순이다(#2348 판단 79): 처리 사건(`_PROC_LAST` — 닫힘·리포트·머지 완료)이 있는 이슈만, 마지막 처리
    때(`pat`) 내림으로. 행에 `pat`·`pkind`(마지막 처리 갈래)가 붙고, `frm` 은 처리 날 기준(그날과 그 앞), `days` 의 열쇠도 처리
    날이다. 칩 수도 처리된 이슈 안에서 센다. `dayev` 는 이 조각 행이 선 처리 날마다 그날 사건 수(`processed_by_kind`).

    `order="sent"` 는 내가 마지막으로 보낸 때 순이다(이슈 #20525 판 2). `sent` 는 `widefind.load_asked` 의 dict(이슈 번호 → 시각)이고,
    그 이슈만 그 시각 내림으로 나온다 — 처리된 순과 같은 길(`pl.pat`·`pl.pkind="sent"`, `frm` 도 보낸 날 기준)이다. 처리된 순만의
    덧값(`dayev`)은 만들지 않는다. `sent` 가 None 이면 `order="desc"` 와 같다.

    돌려주는 dict: `rows`(id·title·state·st(칸 열쇠, 보관이면 `arch`·예약이면 `resv`·일이 안 끝났으면 `pend`)·archived_until·created·started_at·done_at·end_kind·parent_id·
    reports), `total`(거른 결과 전체 수), `remaining`(이 조각 뒤로 남은 수), `days`({만든 날: 건수} — 거른 결과 전체, 문항 13),
    `chips`({`all`·`MADE_STATES`·`report`: 수} — `q`·`frm` 만 건 같은 거르기, 판단 13). 쿼리 세 번(행·날짜·칩), 행마다 묻지 않는다."""
    day = today or today_str()
    st = "arch" if archived else (state if state in MADE_STATES[:-1] else None)
    frm = frm if frm and _MADE_DAY.fullmatch(frm) else None
    asc = order == "asc"
    done = order == "done"
    sentm = order == "sent" and sent is not None
    joined = done or sentm                                   # 처리된 순·보낸 때 순은 `pl`(이슈마다 때 한 건)과 묶는다
    arch = "(state='open' AND archived_until IS NOT NULL AND archived_until>?)"
    rsv, pnd = _resv_sql(resv), _pend_sql(pend)
    has_rep = "EXISTS(SELECT 1 FROM issue_report r WHERE r.issue_id=issue_task.id)"
    src = f" issue_task JOIN ({_PROC_LAST}) pl ON pl.issue_id=issue_task.id" if done else " issue_task"
    sargs = []
    if sentm:                                                # FROM 자리의 `?` 라 SELECT 의 `?`(arch) 뒤, WHERE 의 `?` 앞에 선다
        src = (" issue_task JOIN (SELECT CAST(key AS INTEGER) AS issue_id, value AS pat, 'sent' AS pkind"
               " FROM json_each(?)) pl ON pl.issue_id=issue_task.id")
        sargs = [json.dumps({str(int(k)): v for k, v in sent.items()})]
    dcol = "substr(pl.pat,1,10)" if joined else "substr(created,1,10)"
    base, bargs = " WHERE 1=1", []
    isql, iargs = ids_sql(ids)
    base = base + isql.replace(" id IN", " issue_task.id IN") + _promoted_sql(conn)   # 처리된 순은 `pl` 과 묶여 `id` 만으로는 모호하다
    bargs += iargs
    if q:
        fsql, fargs = _filter_sql(q, conn, works, said)
        base += fsql
        bargs += fargs
    if frm:
        base += f" AND {dcol}" + (">=?" if asc else "<=?")
        bargs.append(frm)
    where, wargs = base, list(bargs)
    if st == "arch":
        where += " AND " + arch
        wargs.append(day)
    elif st == "resv":
        where += " AND " + rsv
    elif st == "pend":
        where += " AND " + pnd
    elif st == "done":
        where += f" AND state='done' AND NOT {pnd}"
    elif st == "open":
        where += f" AND state='open' AND NOT {rsv}" + archive_visible(day)[0]
        wargs.append(day)
    elif st:
        where += f" AND state=? AND NOT {rsv}"
        wargs.append(st)
    if report:
        where += " AND " + has_rep
    rows = []
    for r in conn.execute(
            "SELECT id, title, state, archived_until, wait_since, wait_note, created, started_at, done_at, end_kind, parent_id, pinned, due,"
            " (SELECT COUNT(*) FROM issue_report r WHERE r.issue_id=issue_task.id) AS reports,"
            + (" pl.pat AS pat, pl.pkind AS pkind," if joined else "")
            + f" {arch} AS is_arch, {rsv} AS is_resv, {pnd} AS is_pend FROM" + src + where
            + (" ORDER BY pl.pat DESC, id DESC" if joined else " ORDER BY id " + ("ASC" if asc else "DESC"))
            + " LIMIT ? OFFSET ?",
            [day, *sargs, *wargs, int(limit), max(0, int(offset or 0))]):
        d = dict(r)
        is_arch, is_resv, is_pend = d.pop("is_arch"), d.pop("is_resv"), d.pop("is_pend")
        d["st"] = "resv" if is_resv else "arch" if is_arch else "pend" if is_pend else d["state"]
        rows.append(d)
    days = {r["d"]: r["n"] for r in conn.execute(
        f"SELECT {dcol} AS d, COUNT(*) AS n FROM" + src + where + " GROUP BY d", [*sargs, *wargs])}
    c = conn.execute(
        "SELECT COUNT(*) AS n_all,"
        f" COALESCE(SUM(state='doing' AND NOT {rsv}),0) AS n_doing,"
        f" COALESCE(SUM({rsv}),0) AS n_resv,"
        f" COALESCE(SUM(state='open' AND NOT {rsv} AND NOT {arch}),0) AS n_open,"
        f" COALESCE(SUM(state='hold' AND NOT {rsv}),0) AS n_hold,"
        f" COALESCE(SUM({pnd}),0) AS n_pend,"
        f" COALESCE(SUM(state='done' AND NOT {pnd}),0) AS n_done,"
        f" COALESCE(SUM({arch}),0) AS n_arch,"
        f" COALESCE(SUM({has_rep}),0) AS n_report FROM" + src + base,
        [day, day, *sargs, *bargs]).fetchone()
    total = sum(days.values())
    out = {"rows": rows, "total": total,
           "remaining": max(0, total - max(0, int(offset or 0)) - len(rows)), "days": days,
           "chips": {k: c["n_" + k] for k in ("all", *MADE_STATES, "report")}}
    if done:
        out["dayev"] = processed_by_kind(conn, [str(r["pat"] or "")[:10] for r in rows])
    return out


def title_rows(conn, *, ids=None):
    """필터 칸이 제목으로 찾는 모집단(이슈 #20645) — 만든 순 「전체」와 같은 이슈의 id·title·state. `ids` 는 `made_rows` 와 같다."""
    isql, iargs = ids_sql(ids)
    return conn.execute("SELECT id, title, state FROM issue_task WHERE 1=1" + isql + _promoted_sql(conn), iargs).fetchall()


def made_count(conn, q="", *, state=None, today=None, resv=(), pend=(), works=None, ids=None, said=None):
    """만든 순 「전체」에서 `q` 에 맞는 수 — `made_rows(q=q)["total"]` 와 같은 수를 COUNT 한 번으로(차례별 거르기 길잡이
    「끝난 이슈까지 만든 순에서 보기 — n건」, 이슈 #2344 판단 7·41). 행·날짜·칩 세 쿼리를 다 돌릴 까닭이 없다.
    `state="open"` 이면 만든 순 「대기」 칸의 수(`open` 이고 보관도 예약(`resv`)도 아님 — 같은 `resv` 를 준 `made_rows` 와 같다) — 차례별
    「대기 n건 모두 — 만든 순 「대기」」 줄의 n 이 누른 뒤 서는 쪽의 수와 같게(판단 40). `state="done"` 이면 만든 순 「끝남」 칸의 수
    (`made_rows(state="done", q=q)["total"]` 와 같다) — 할 일 화면의 n 이 누르면 서는 쪽의 수와 같게. `state="pend"` 는
    「닫힘 · 일 아직」 칸의 수다 — 둘 다 같은 `pend` 를 준 `made_rows` 와 같다(이슈 #20270). `state="hold"` 는 「보류」 칸의 수다 — 할 일
    화면의 「보류 n」이 여는 쪽과 같게(이슈 #20619). `ids` 는 `made_rows` 와 같다."""
    fsql, fargs = _filter_sql(q, conn, works, said)
    isql, iargs = ids_sql(ids)
    sql, args = "SELECT COUNT(*) FROM issue_task WHERE 1=1" + isql + fsql + _promoted_sql(conn), [*iargs, *fargs]
    if state == "open":
        clause, day = archive_visible(today)
        sql += f" AND state='open' AND NOT {_resv_sql(resv)}" + clause
        args.append(day)
    elif state == "done":
        sql += f" AND state='done' AND NOT {_pend_sql(pend)}"
    elif state == "pend":
        sql += " AND " + _pend_sql(pend)
    elif state == "hold":
        sql += f" AND state='hold' AND NOT {_resv_sql(resv)}"
    return int(conn.execute(sql, args).fetchone()[0])


# 가벼운 판(이슈 #2344 판 2, 판단 18·20·42) — 이슈 하나를 들여다보는 판이 싣는 최근 리포트 수(셋, 넷 이상이면 「모두」 줄).
PEEK_REPORTS = 3


def recent_reports(conn, iid, n=PEEK_REPORTS):
    """(최근 리포트 `n` 건 [{id, title, created}] 새것부터, 리포트 수) — 가벼운 판과 차례별 패널의 리포트 덩이(판단 19·20)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, created FROM issue_report WHERE issue_id=? ORDER BY id DESC LIMIT ?", (int(iid), int(n)))]
    total = rows and conn.execute("SELECT COUNT(*) FROM issue_report WHERE issue_id=?", (int(iid),)).fetchone()[0]
    return rows, int(total or 0)


def peek(conn, iid, *, today=None):
    """가벼운 판(`GET /issues/<id>/peek`) 재료 한 벌 — 없는 이슈면 None. 쿼리 넷(이슈·리포트 둘·결정, 앞 이슈가 있으면 하나 더).

    돌려주는 dict: 이슈 칸(id·title·state·archived_until·created·started_at·done_at·end_kind·parent_id)과 `st`(만든 순 칸 열쇠 —
    `open` 이고 `archived_until > 오늘` 이면 `arch`, `made_rows` 와 같은 경계), `reports`·`report_count`(`recent_reports`),
    `decisions`(열린 결정 [{seq, title, deferred}] `seq` 차례 — `deferred` 는 밀어 둔 결정, 이슈 #1936), `parent`({id, title} 또는 None)."""
    r = conn.execute("SELECT id, title, state, archived_until, wait_since, wait_note, created, started_at, done_at, end_kind, parent_id"
                     " FROM issue WHERE id=?", (int(iid),)).fetchone()
    if r is None:
        return None
    d = dict(r)
    day = today or today_str()
    arch = d["state"] == "open" and bool(d["archived_until"]) and d["archived_until"] > day
    d["st"] = "arch" if arch else d["state"]
    d["reports"], d["report_count"] = recent_reports(conn, iid)
    d["decisions"] = [{"seq": x["seq"], "title": x["title"], "deferred": bool(x["deferred_at"])}
                      for x in conn.execute("SELECT seq, title, deferred_at FROM issue_decision"
                                            " WHERE issue_id=? AND state='open' ORDER BY seq", (int(iid),))]
    p = d["parent_id"] and conn.execute("SELECT id, title FROM issue WHERE id=?", (int(d["parent_id"]),)).fetchone()
    d["parent"] = dict(p) if p else None
    return d


def list_ideas(conn, *, parent_id=None, limit=200, any_parent=False):
    """인박스 조각(이슈 #354). 이슈가 아니므로 `issue_task` 뷰가 아니라
    표를 직접 본다 — 뷰는 정확히 이 행들을 가리려고 있다. `any_parent` 는
    묶인 조각까지 한 번에(이미 실린 팀 마크를 가릴 때 — 묶인 조각도 실렸다)."""
    sql = "SELECT * FROM issue WHERE kind='idea'"
    args = []
    if any_parent:
        pass
    elif parent_id is None:
        sql += " AND parent_id IS NULL"      # 묶인 조각은 부모 밑에서 그린다
    else:
        sql += " AND parent_id=?"
        args.append(int(parent_id))
    sql += " ORDER BY COALESCE(rank, id) DESC, id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def promote(conn, iid):
    """조각 → 이슈. 발사·승격이 부른다. 조각이 아니면 False(멱등하지 않다 —
    이미 이슈인 것을 다시 올리는 호출은 버그이므로 조용히 통과시키지 않는다).

    size 도 이 UPDATE 에서 같이 채운다(이슈 #703 크기 게이트) — 게이트는
    kind='idea' 를 면제하므로 조각은 size 없이 태어나는 게 정상이지만,
    승격은 그 조각이 게이트 대상(kind<>'idea', `issue_task` 뷰·판정 큐)으로
    넘어가는 이음매다. 여기서 안 채우면 "size 빈 이슈 = 게이트 이전
    소급분" 이라는 불변식이 깨지고 게이트 이후에도 계속 반례가 들어온다.
    비어 있으면(''·NULL 둘 다 가능 — TEXT 컬럼에 NOT NULL 이 없다) 공장값과
    같은 M, 이미 값이 있으면(드물지만 조각도 size 를 받을 수 있다) 그대로.

    합류한 콘솔에서는 커밋 뒤 팀 판정을 한다(이슈 #2294 판 C 3.6) — 조각은 만들 때 판정하지 않으므로 이슈가 되는
    이 순간이 판정 자리다. 팀 조건이면 `teamsync.on_idea_promoted` 가 `team_pending` 에 올릴 줄을 넣는다. 그 실패는
    승격을 되돌리지 않는다(승격은 이미 커밋됐다)."""
    cur = conn.execute(
        "UPDATE issue SET kind='normal',"
        " size=COALESCE(NULLIF(size,''), 'M'), updated=?"
        " WHERE id=? AND kind='idea'",
        (_now(), int(iid)))
    conn.commit()
    if cur.rowcount != 1:
        return False
    ts = _teamsync(conn)
    if ts is not None:
        try:
            ts.on_idea_promoted(conn, int(iid))
        except Exception:  # noqa: BLE001 — 올릴 줄 넣기가 승격을 거짓으로 만들지 않는다
            traceback.print_exc()
    return True


def claude_queue(conn):
    """클로드 위임 큐(이슈 #200) — `state='open' AND owner='claude'`, doing·
    hold·done 은 제외한다. `owner_hint` 는 절대 참조하지 않는다 — 오제안이
    큐에 못 들어간다."""
    # 보관분은 위임 큐에서도 뺀다(이슈 #712) — 큐는 "다음에 돌릴 것" 목록이라
    # 보관한 일이 남아 있으면 사람이 그 칸을 매번 건너뛰며 읽어야 한다.
    arch, arch_day = archive_visible()
    rows = conn.execute(
        "SELECT * FROM issue_task WHERE state='open' AND owner='claude'"
        " AND is_req=0" + arch + _ORDER, (arch_day,))
    return [dict(r) for r in rows]


# 발사 큐 전용 정렬(이슈 #703 spec §7). **_ORDER 를 쓰지 않는다.**
# _ORDER 는 화면 정렬이고 마지막 조각이 `id DESC` 라 오래된 것이 영원히 안
# 뜬다(실측: open 43건 중 rank 20건, prio≠normal·due 각 0건 → 23건이 최신
# 순으로 떨어진다). 적체를 줄이는 것이 목적이라 방향이 반대인 것이 맞다.
# **_ORDER 자체는 건드리지 마라** — 화면 정렬이 통째로 바뀐다(컨트롤러 R15,
# _ORDER 의 마지막 조각이 지금도 `id DESC` 임을 재확인했다).
#
# **rank 를 안 본다 — 수리 라운드 1 에서 뺐다.** 처음엔 "사람이 손으로
# 매긴 순서가 먼저"라는 뜻으로 rank 를 앞자리에 넣었는데, 컨트롤러가 사본
# DB 를 직접 재서 그 전제가 틀렸음을 잡았다: open 43건 중 순위 최하 5개가
# 정확히 최근 5건(#699~#703, rank -5~-1, 9/19·9/20 등록)이고, 8/19 부터
# open 인 #92 는 rank=NULL 이라 `(rank IS NULL) ASC` 아래 순위 매겨진
# 20건 전부보다 밀린다 — `create()` 가 parent_id 없는 open 이슈에 MIN-1
# 을 즉시 주는 것(tracker.py:1037, 이슈 #189 4항, 화면 새 등록 최상단
# 계약)이 원인이다. 즉 이 컬럼은 "사람이 정한 순서"가 아니라 "최근에
# 등록한 순서"이고, 그걸 큐 정렬에 넣으면 spec §7 이 막으려는 바로 그
# 증상("최신부터 뜨고 오래된 것은 영원히 안 뜬다")이 방향만 바꿔 그대로
# 재발한다. spec §7 은 "오래된 것부터"라고만 하지 rank 는 언급하지 않는다
# — 특정 이슈를 지금 당장 돌리고 싶으면 화면에서 직접 발사하면 된다.
#
# **우선순위·기한이 앞이다(이슈 #914 spec 4.4).** 관리인은 우선순위 메모가 지목한
# 일을 `--prio high` 로 승인한다 — 그 일이 대기열 앞에 서야 메모가 발사 순서에
# 닿는다. 같은 우선순위 안에서는 기한 이른 것, 기한 없는 것은 그 뒤다. 마지막
# 기준은 여전히 「오래된 것부터」다(rank 는 계속 안 본다).
_QUEUE_ORDER = (" ORDER BY CASE prio WHEN 'high' THEN 0 WHEN 'normal' THEN 1"
                " ELSE 2 END, (due IS NULL) ASC, due ASC, created ASC, id ASC")


def _far_blocker(conn, ids):
    """`이슈 → 다른 PC 때문에 지금 못 띄우는 까닭` — 후보 `ids` 의 세션과 PC 의 형편을 한 번만 읽는다. 다른 PC 가 없으면 아무것도 안 읽고, 못 읽으면
    안 막는다(발사 앞의 가드가 거절한다)."""
    import sessguard           # 함수 안 — sessguard 가 이 모듈을 부른다
    try:
        ask = sessguard.far_blocks(conn, ids) if sessguard.has_far() else None
    except sessguard.RegistryError:
        ask = None

    def why(iid):
        try:
            return ask is not None and ask(iid)
        except sessguard.RegistryError:
            return ""
    return why


def launch_queue(conn, limit=2, as_claude=None, pinned=None):
    """자동 발사 후보. 칩이 🟢 인 것을 `_QUEUE_ORDER`(우선순위 → 기한 → 오래된 것)
    순으로 limit 건. `limit=None` 이면 상한 없이 전부다(이슈 #914 — 대기열 순번을
    세는 `issues.launch_ready_now` 용).

    SQL 로 거를 수 있는 것(state·owner)은 SQL 이, 칩이 정하는 것(결정·의존·
    태그)은 triage_chip 이 거른다 — 조건을 두 벌로 적으면 화면의 칩과 배치가
    고르는 것이 어긋날 자리가 생긴다. **사람이 읽는 칩과 기계가 보는 조건이
    같은 것**이 이 설계의 요점이다.

    `as_claude` 에 번호를 주면 그 이슈 하나만, 담당이 클로드라고 치고 같은 조건으로
    거른다(이슈 #20621 — 담당을 고르기 전에 「뜨나」를 묻는다). 아무것도 쓰지 않는다.

    다른 PC 의 세션이 막는 이슈(`sessguard.far_block`, 이슈 #20676)도 뺀다 — 같은 까닭으로 `limit` 을 먹지 않게.

    구동기 표식(`driver.pin_refusal`, 이슈 #20637)에 막힌 것은 빼고, 목록 `pinned` 를 주면 거기에 (행, 까닭)으로 담는다 — 고른 뒤 막히면
    tick 마다 선점했다 되돌린다. 갈 PC 에 갖출 것이 모자란 것(`farwait.short_of`)도 거기 담는다. 부르는 쪽이 `issues.tell_pin` 에 준다."""
    # 보관분은 이 큐에 안 든다(이슈 #712). **여기가 유일한 자리는 아니다** —
    # 저장소에서 `issues._auto_launch` 를 부르는 자리는 열다섯이다(호출문 기준 — ⑬ 은 부르지 않아 세지 않는다).
    # 자리마다 자동 발사 문(`launchgate.block`, 이슈 #20018)에 댈 길 `by` 가 다르다. 문이 길마다 무엇을
    # 보는지는 `launchgate._SEES` 가 정본이고, 여기는 **어느 자리가 어느 길인지**를
    # 센다. 개수와 자리별 게이트는 이 목록 한 곳에 적고 다른 주석은 여기를 가리킨다
    # (이슈 #759). 자리가 늘면 `tests/test_launchgate.py` 가 짚는다.
    #   ① `by="queue"` 승인 발사 `issues.launch_ready_now`(이슈 #914) — 관리인 승인(`steward.act`)·
    #      tick(`batch.fill_launch_queue`)이 부른다. 게이트는 이
    #      함수의 조건(열림·담당 클로드·칩 🟢·보관·조각 아님)에 동시 상한(`launch.queue_cap`)과
    #      대기열 순번을 더한 것이고, 발사 바로 앞에서 조정 이슈가 아닌 이슈를 open→doing 으로
    #      선점한다(같은 이슈 둘 발사 방지, 최종 리뷰 I-1). 실패하면 `hold:no-launch` 를 달고 열림으로 되돌린다(사람
    #      차례) — 조정 이슈의 일시 결과(`coord.retry_later`)와 문에 막힌 것(`launch-held`)은 빼고.
    #   ② `by="event"` push 재개 `batch.resume_on_push` — `push_waiters` 가 먼저 묻는다.
    #   ③ `by="event"` 남의 머지 재개 `batch._launch_waiter` — `batch.resume_on_merge`(착지 때)와 `batch.retry_missed_wakes`(못 전한
    #      깨우기를 머지 워커 tick 이 다시 민다, 이슈 #20031)가 부르고, 둘 다 `merge_waiters` 가 먼저 묻는다(미완 선행은
    #      그쪽이 머지된 이슈를 빼고 따로 센다).
    #   ④ `by="answer"` 결정 재개 `batch.resume_on_decision` — 보관·보류는 사유를 로그에 남기려고 먼저 거른다. 발사 조각은
    #      `batch._launch_round` 이고 팀원 요청 이어 가기 `batch.resume_on_ask`(이슈 #20494)도 같은 조각으로 띄운다 — 닫힘·보류·
    #      보관·다시 챙길 날은 그쪽도 먼저 거른다.
    #   ⑤ `by="event"` 닫기의 다음 판 `issues.handle_close_api` — 먼저 묻고 안 쏜 까닭을 응답에 싣는다.
    #   ⑥ `by="own"` 합격선 안 이어달리기 `issues._continue_round`(`_handoff_continue`·`_handoff_wait_merge` 가 부른다)
    #   ⑦ `by="event"` 인계 후속 `issues.handle_handoff_api` — 방금 만든 열린 이슈다.
    #   ⑧ `by="hand"` 코드 코멘트 발사 `console._launch_for_comment`(이슈 #746) — 사람이 /code
    #      화면에서 보낸 것이라 문을 지나지 않는다.
    #   ⑨ `by="event"` 판 밖 발사 `issues._spawn_fire`(이슈 #768) — 입구가 둘이다.
    #      `issues.handle_spawn_api` 는 방금 등록한 열린 S 이슈만 띄운다 —
    #      대상 게이트는 open·S·세션 없음·담당(owner) 없음·등록 세션 일치,
    #      호출 세션이 비면 추가로 issue-new CLI 가 등록한 이슈만이다(접면
    #      리뷰 F9, 담당 게이트는 최종 리뷰 FR-M2). `batch.resume_on_slot`
    #      은 `slot_waiters` 가 보관·세션·open 아닌 것, S 아닌 크기·담당
    #      (owner) 있는 것(컨트롤러 룰링 F1a), 문에 막힌 것을 거른다. 둘 다 옵션은 설정
    #      값이고 누가 바랐나로 갈린다(`issues._is_asked`, 이슈 #20432).
    #   ⑩ `by="own"` 조각 발사 `issues.handle_coord_launch_api`(이슈 #841, `bin/coord-launch`)
    #      — 게이트는 `coord.launch_gate` 1~4단계(조각이 열림이고 보관 중이 아님·
    #      부모 원장의 「대기」행·모델 칸과 합격선·의존)와 `sessguard.check_start`
    #      다. 쉬는 세션도 정지하지 않고 거절한다. 옵션은 원장의 model·effort
    #      이고 사슬 백스톱은 조각이라 건너뛴다.
    #   ⑪ `batch._wake_same_issue`(이슈 #1779) — 부르는 쪽이 길을 넘긴다. 옵션은 `_decision_resume_opts` 다.
    #      착지 깨우기 `batch._resume_self` 는 자기 머지를 기다린다고 건 이슈면 `by="own"`, 판 장부만 있으면
    #      `by="event"` 다(닫힘·보류는 그 함수가 거른다). 날짜 깨우기 `batch.wake_waiting_pans`(배치 잡 「판 깨우기」)는
    #      `by="date"` 다 — 기다림 판의 날짜와 이슈 행에 적은 예약(이슈 #20018)을 같은 자리가 띄운다. 판 기다림이 세운
    #      옛 보류(`pan_ledger.wait_hold_is_ours`)만 진행으로 되돌린 뒤 부른다.
    #   ⑫ `batch._launch_parked` — 맡겨 둔 회차를 맡긴 자리의 길(`by`)·옵션 그대로 다시 부른다. 계정 여유 대기(`wait:acct`, 사건
    #      `acct_wait`, 이슈 #20259)는 `batch.resume_on_acct` 가, 다른 PC 대기(`wait:pc`, 사건 `pc_wait`, 이슈 #20676)는
    #      `batch.resume_on_pc` 가 부른다. 막힌 동안은 `acct_block` 이나 그 PC 하나만 묻고 돌아간다.
    #   ⑬ `by="daily"` 꺼진 조수의 새 세대 `secretary.renew`(이슈 #20111, 배치 잡 `secretary-renew`) — `_auto_launch` 가 아니라
    #      사람이 누르는 시작과 같은 길(`secretary.start`)로 띄운다. 조수 이슈가 없으면 만들지 않는다.
    #   ⑭ `by="event"` 선행 해제 발사 `issues._wake_unblocked`(이슈 #1763) — 머지 요청이 한 건도 없는 선행이 닫혀 마지막
    #      선행이 풀린 `wait:merge` 대기자를 닫기 꼬리(`_emit_unblocked`)가 띄운다. 고르는 것은 ③ 과 같은 `merge_waiters` 다.
    #   ⑮ `by="answer"` 뒤집기 `settleflip._launch`(이슈 #20794) — 사람이 정한 것을 뒤집어 한 번도 안 뜬 이슈를 띄운다. 「위임대기」인
    #      이슈는 띄우지 않고 표식만 단다. 뜬 적이 있는 이슈는 ④ 로 간다.
    #   ⑯ `by="queue"` 아침 발사 `disposition._launch_one`(이슈 #20794, 배치 잡 `dispose-release`) — 띄우기로 정한 채 풀린 「위임발사」
    #      이슈를 ① 과 같은 동시 상한 안에서 띄운다. 못 뜬 것은 표식이 남아 다음 날 아침에 다시 간다.
    #   세션 목록 「띄우기 ▸」(`sessionlist.handle_launch`)와 이슈 상세의 한 번 누름은 이 함수가 아니라 손 발사 길
    #   `issues._quick_launch` 를 탄다(이슈 #1487) — 문을 지나지 않는다.
    arch, arch_day = archive_visible()
    # 조각은 담당이 claude 여도 이 큐에 안 든다(이슈 #841 최종 리뷰 I-1). 큐는 `coord.launch_gate` 를 안 타서
    # 사람이 판정 칸에서 「클로드」를 누른 조각을 원장의 「대기」·model·effort 도, 앞 조각의 머지 확인도 없이
    # 띄웠다. 거르는 일은 SQL 이 하므로 거른 행이 `limit` 을 먹지 않는다.
    frag, frag_args = without_coord_clause()
    # 팀 이슈는 담당이 나인 것만(이슈 #2294 판 C 3.9) — 남의 담당은 그 PC 가 띄운다. 여기서 거르므로 순번
    # (`issues.launch_ready_now`)도 남의 이슈를 세지 않는다.
    mine = mine_clause(conn, "issue_task.id")
    who, who_args = "owner='claude'", ()
    if as_claude is not None:
        who, who_args = "issue_task.id=?", (int(as_claude),)
        # 화면에서 담당을 정하면 빈 팀 담당에 내가 채워진다(`update`) — 채워질 값으로 거른다. 이미 클로드면 안 채워진다
        if unassigned_team(conn, as_claude) and _teamsync(conn).login(conn):
            mine = "issue_task.owner<>'claude'"
    # 다시 챙길 날이 걸린 이슈는 날짜가 지나도 안 든다(이슈 #20147 규칙 가) — 문(`launchgate`)도 막지만, 고른 뒤 막히면 그 행이
    # tick 마다 `limit` 자리를 먹어 뒤의 이슈가 못 뜬다.
    rows = conn.execute(
        f"SELECT * FROM issue_task WHERE state='open' AND {who} AND wait_since=''"
        " AND is_req=0" + arch + frag + f" AND {mine}" + _QUEUE_ORDER, (*who_args, arch_day, *frag_args)).fetchall()
    if as_claude is not None:
        rows = [dict(r, owner="claude") for r in rows]
    ids = [r["id"] for r in rows]
    blockers = open_blockers_map(conn, ids)
    decisions = open_decisions_map(conn, ids)
    out, far = [], None
    for row in rows:
        chip, _ = triage_chip(row, decisions.get(row["id"], []),
                              blockers.get(row["id"], []))
        if chip != "ready" or WAIT_API_TAG in (row["tags"] or "").split(","):       # API 자리를 기다리는 줄이 띄운다(`batch.resume_on_acct`)
            continue
        far = _far_blocker(conn, ids) if far is None else far
        if held := far(row["id"]):
            if pinned is not None:
                import farwait     # 함수 안 — farwait 가 이 모듈을 부른다
                if farwait.short_of(held) and team_auto_here(conn, row["id"]):
                    pinned.append((dict(row), held))
            continue
        if not team_auto_here(conn, row["id"]):
            continue           # 다른 PC 가 띄울 팀 이슈(이슈 #20524) — 거른 행이 `limit` 도 순번도 먹지 않는다
        if DRIVER_TAG_PREFIX in (row["tags"] or ""):
            import driver      # 함수 안 — driver 가 이 모듈을 부른다
            import issues
            if why := driver.pin_refusal(conn, row, lambda row=row: issues.auto_model(conn, row)):
                if pinned is not None:
                    pinned.append((dict(row), why))
                continue
        out.append(row)
        if limit is not None and len(out) >= int(limit):
            break
    return out


def claude_active_count(conn):
    """위임 카드용(이슈 #200 접면 리뷰 Critical, 지금은 `delegate_model`) — `owner='claude'`
    이면서 `state IN ('doing','hold')` 인 이슈 개수. `claude_queue` 는 open 만
    세므로, 세션이 잡아 진행(doing)하거나 보류(hold)로 넘긴 이슈는
    위임 카드 어디에도 안 뜨는 블랙홀이 생긴다 — 세션이 죽으면 완전히 실종된다.
    `owner_hint` 는 참조하지 않는다(claude_queue 와 같은 관례).

    **보관은 안 가린다**(이슈 #712) — doing·hold 만 세는데 보관한 열린 이슈는
    애초에 그 둘이 아니라 범위 밖이고, 진행 중인 세션이 있는 이슈가 보관을
    이유로 카드에서 사라지면 그게 #200 이 막으려던 블랙홀 그대로다.

    **이 숫자를 발사 상한 계산에 그대로 쓰지 마라**(최종 리뷰 I1) — 카드는
    "세션이 죽어도 사람이 볼 일로 남아야" 정확한 것과, 발사 게이트는
    "죽은 세션은 슬롯을 비워야" 정확한 것이 서로 반대다. 발사 쪽은
    `issues._live_claude_active_count`(살아 있는 세션과 교집합)를 써라 —
    이 함수는 카드용으로 그대로 둔다."""
    return conn.execute(
        "SELECT COUNT(*) FROM issue_task"
        " WHERE owner='claude' AND state IN ('doing','hold')"
    ).fetchone()[0]


def claude_active_rows(conn):
    """`claude_active_count` 와 같은 조건의 **행**(이슈 #703 최종 리뷰 I1) —
    보관도 그쪽과 같이 안 가린다(이슈 #712) —
    `issues._live_claude_active_count` 가 각 행의 살아 있는 세션 여부를
    확인하려면 id 가 필요해 개수만으론 부족하다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task"
        " WHERE owner='claude' AND state IN ('doing','hold')")]


def reorder(conn, ids):
    """ids(정수 또는 십진 문자열) 순서대로 rank=1..N — 한 트랜잭션.

    화면이 보낸 목록에 **없는** 이슈의 rank 는 건드리지 않는다. 드래그는 필터
    없는 /issues 에서만 열리므로 목록 밖은 limit 초과분 · 접힌 사슬의 숨은
    구성원(이슈 #30 — 펼친 화면은 reorder 잠금이라 UI 로 rank 를 얻을 길 없음) ·
    표시 행 자체가 done 인 사슬(=전부 done, 완료 행은 끌 수 없다)이다. limit 초과분 잔류는 개인 도구 규모상 수용.

    **done 인 이슈도 여기로 들어올 수 있다**(스펙 2026-08-17 A 이후): 접힌 행의
    `data-rid` 는 root 이고 표시 행은 말단 미완이라, root 가 done 인 사슬을
    드래그하면 done 인 root 가 rank 를 받는다. 의도된 동작이다 — 사슬의 순번은
    root 에 사는 게 계약이라(collapse_chains 의 `_sort`) 그래야 옮긴 자리가
    유지된다. 정렬 첫 키가 완료 여부라 done 자신이 위로 올라오지도 않는다.
    update() 가 완료 전이에서 rank 를 지우는 것(리뷰 I1)과 어긋나 보이지만
    방향이 다르다: 거기서 지우는 것은 **자동으로 붙어 있던 낡은 순번**이고,
    여기서 붙는 것은 사용자가 방금 그 사슬에 매긴 순번이다.

    `updated` 는 건드리지 않는다 — 그 컬럼은 4주+ 정체 판정(is_stale)의
    근거라, 순서만 옮겼는데 정체 표식이 리셋되면 안 된다.

    비십진 id·중복 id·빈 목록은 통째로 False(아무것도 안 바꿈) — 부분 적용은
    화면 순서와 DB 순서가 어긋난 채 성공처럼 보이게 만든다. 없는 id 의
    UPDATE 는 0행 no-op 이라 그대로 둔다(드래그 중 다른 세션이 지운 이슈)."""
    clean = []
    for x in ids:
        s = str(x)
        if not s.isdecimal():
            return False
        clean.append(int(s))
    if not clean or len(set(clean)) != len(clean):
        return False
    for n, iid in enumerate(clean, 1):
        conn.execute("UPDATE issue SET rank=? WHERE id=?", (n, iid))
    conn.commit()
    return True


# 일정 화면(이슈 #49) 조작의 허용값. 기간은 0.25일(2시간)~30일 — 밖은 오타나
# 드래그 폭주다(400 으로 거른다). updated 는 안 건드린다: reorder 와 같은
# 이유로, 편성만 바꿨는데 4주+ 정체 판정이 리셋되면 안 된다.
SCHED_MODES = ("", "off")
PLAN_DAYS_MIN, PLAN_DAYS_MAX = 0.25, 30.0


# ── 기한부 보관(이슈 #712) ──────────────────────────────────────────────
# 보관은 **늘 사람이 명시적으로** 한다 — 자동 보관은 없다. 그리고 **늘 기한을
# 진다** — 기한 없는 보관은 되돌아올 약속이 없어서 느린 「안 함」이 된다.
# `sched='off'`(일정제외)·`hold`(사람 차례)를 재활용하지 않는 것도 같은 이유로
# 사용자가 정한 것이다: 저 둘은 이미 다른 뜻을 지고 있다.

def _is_day(s):
    """정규형 'YYYY-MM-DD' 만 참.

    `date.fromisoformat` 의 참/거짓만 보면 부족하다 — 3.11 부터 '20261021'
    같은 압축형도 통과하는데, 이 칸은 SQL 에서 **문자열로** 비교되므로
    정규형이 아닌 값이 한 번 들어오면 `archived_until<=?` 를 쓰는 모든 자리가
    조용히 어긋난다(가려야 할 것이 보이거나 그 반대). 그래서 파싱 성공이
    아니라 **왕복 일치**로 잰다."""
    if not isinstance(s, str):
        return False
    try:
        return _dt.date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False



def _is_stamp(s):
    """정규형 'YYYY-MM-DDTHH:MM' 만 참(이슈 #20485 3-2) — `_is_day` 와 같은 까닭으로 왕복 일치로 잰다."""
    if not isinstance(s, str) or len(s) != 16 or s[10] != "T" or not _is_day(s[:10]):
        return False
    try:
        return _dt.datetime.strptime(s[11:], "%H:%M").strftime("%H:%M") == s[11:]
    except ValueError:
        return False


def archive(conn, iid, until):
    """`until` 까지 보관 — 목록·큐에서 가린다. 성공 True, 거절 False.

    **오늘은 거절한다.** 단순히 과거만 막으면 "오늘까지 보관"이 통과하는데,
    가리는 조건이 `archived_until > 오늘` 이라 그 행은 저장 직후에도 그대로
    보인다 — 로그만 "보관했다"고 말하고 화면은 안 변하는 거짓말이 된다.
    되돌아올 날이 최소 내일이어야 보관이 뜻을 가진다."""
    if not _is_day(until):
        return False
    if until <= today_str():
        return False
    row = get(conn, iid)
    # 다시 챙길 날이 걸린 행은 보관하지 않는다(이슈 #20147 규칙 나) — 날짜를 덮으면 기다리는 것이 그냥 보관이 된다.
    if row is None or recheck.on(row):
        return False
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?",
                 (until, int(iid)))
    add_log(conn, iid, f"보관 — {until} 까지")
    conn.commit()
    return True


def unarchive(conn, iid):
    """보관 해제 — 칸을 **지운다**. 만료로 돌아온 것과 달리 사람이 직접
    되돌린 것이라 「돌아옴」 표식을 남길 이유가 없다.

    **보관된 적 없는 이슈면 아무것도 안 하고 False 다**(컨트롤러 판정,
    이슈 #712). 무해한 no-op 처럼 보이지만 아니다: 그냥 통과시키면 로그가
    한 줄 붙어, 아무것도 안 바뀌었는데 "손 안 댄 지 오래"라는 사실이
    지워진다. 화면은 보관 중인 행에만
    「보관 해제」를 내므로 이 False 를 볼 일이 없다."""
    row = get(conn, iid)
    # 다시 챙길 날은 「보관 해제」로 풀지 않는다 — 지우기는 `recheck_clear`(로그 「다시 챙길 날 지움」)다(이슈 #20147).
    if row is None or not (row.get("archived_until") or "") or recheck.on(row):
        return False
    conn.execute("UPDATE issue SET archived_until=NULL WHERE id=?", (int(iid),))
    add_log(conn, iid, "보관 해제 — 지금 돌아옴")
    conn.commit()
    return True


def _clear_returned_archive(conn, iid, day=None):
    """**이미 지난** 보관 날짜만 지운다(커밋은 호출자 몫).

    비대칭이 요점이라 한 자리에 모아 둔다.

    · 보관 **중**(미래)인 행은 그대로 둔다 — 제목 한 줄 고쳤다고 보관이
      풀리면 편집이 조용한 복귀가 되고, 사용자는 자기가 미뤄 둔 일이 왜
      다시 목록에 섰는지 알 길이 없다.
    · 이미 **돌아온**(과거) 행은 지운다 — 그 값은 그때부터 「돌아옴」 표식
      하나로만 쓰이는데, 사람이 그 이슈에 손을 댔다는 것은 돌아온 사실을
      이미 받아들였다는 뜻이다. 안 지우면 그 알약이 영원히 붙어 있다.

    · 다시 챙길 날(`wait_since` 가 찬 행, 이슈 #20147)은 지우지 않는다 — 지난 날짜가 곧 「챙길 차례」라, 제목 한 줄 고쳤다고
      사라지면 챙길 일을 놓친다. 그 날짜는 완료·날짜 다시·날짜 지우기로만 빠진다."""
    conn.execute(
        "UPDATE issue SET archived_until=NULL WHERE id=? AND wait_since=''"
        " AND archived_until IS NOT NULL AND archived_until<=?",
        (int(iid), day or today_str()))


def _recheck_prev(r):
    return (r["archived_until"] or "", r["wait_since"] or "", r["wait_note"] or "")


def recheck_set(conn, iid, until, since, note, *, commit=True):
    """다시 챙길 날을 넣거나 고친다(이슈 #20147) — 세 칸(`archived_until`·`wait_since`·`wait_note`)을 쓰고 앞 값
    `(날짜, 첫날, 글)` 을 준다(없던 칸은 빈 글).

    거절이면 아무것도 안 쓰고 None — 없는 이슈, 닫힌 이슈, 꼴이 아닌 날짜·첫날, 첫날이 앞날, 그리고 **날짜가 지금 값과 다른데
    오늘이거나 지났다**. 오늘을 받으면 저장 직후에도 목록에 서 있어 넣은 뜻이 없다(`archive` 와 같은 까닭). 지금 걸린 지난 날짜를
    그대로 두고 글이나 첫날만 고치는 것은 받는다(규칙 카).

    로그는 날짜가 바뀌었거나 처음 걸 때만 `다시 챙길 날 YYYY-MM-DD` 한 줄 — 글·첫날만 고치면 남기지 않는다. 기다리는 것은
    어떤 로그에도 적지 않는다. 글은 `recheck.clean_note` 로 한 줄로 편다."""
    if not _is_day(until) or not _is_day(since):
        return None
    today = today_str()
    if since > today:
        return None
    r = conn.execute("SELECT state, archived_until, wait_since, wait_note FROM issue WHERE id=?", (int(iid),)).fetchone()
    if r is None or r["state"] == "done":
        return None
    prev = _recheck_prev(r)
    if until != prev[0] and until <= today:
        return None
    note = recheck.clean_note(note)
    conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=?, updated=? WHERE id=?",
                 (until, since, note, _now(), int(iid)))
    if until != prev[0] or not prev[1]:
        add_log(conn, iid, f"다시 챙길 날 {until}", commit=False)
    if commit:
        conn.commit()
    return prev


def recheck_clear(conn, iid, *, commit=True):
    """다시 챙길 날을 지운다(이슈 #20147) — `wait_since` 가 찬 행만 세 칸을 비우고 로그 `다시 챙길 날 지움`, 앞 값을 준다.
    걸려 있지 않으면(그냥 보관 포함) 아무것도 안 쓰고 None."""
    r = conn.execute("SELECT archived_until, wait_since, wait_note FROM issue WHERE id=? AND wait_since<>''",
                     (int(iid),)).fetchone()
    if r is None:
        return None
    prev = _recheck_prev(r)
    conn.execute("UPDATE issue SET archived_until=NULL, wait_since='', wait_note='', updated=? WHERE id=?",
                 (_now(), int(iid)))
    add_log(conn, iid, "다시 챙길 날 지움", commit=False)
    if commit:
        conn.commit()
    return prev


def recheck_restore(conn, iid, until, since, note, *, log=True, commit=True):
    """되돌리기 전용(이슈 #20147) — 10초 되돌리기·닫기 취소·합치기 풀기가 앞 값을 그대로 되살린다. 날짜 꼴만 본다(지난 날도
    받는다 — 되살리는 것은 사람이 이미 넣었던 값이다). `log` 면 `다시 챙길 날 되돌림` 한 줄. 썼으면 True."""
    if not _is_day(until) or not _is_day(since):
        return False
    cur = conn.execute("UPDATE issue SET archived_until=?, wait_since=?, wait_note=?, updated=? WHERE id=?",
                       (until, since, recheck.clean_note(note), _now(), int(iid)))
    if cur.rowcount and log:
        add_log(conn, iid, "다시 챙길 날 되돌림", commit=False)
    if commit:
        conn.commit()
    return cur.rowcount > 0


def recheck_due_ids(conn, today):
    """챙길 차례인 이슈 번호들 — 다시 챙길 날이 오늘이거나 지났고 닫히지 않았다(이슈 #20147)."""
    return {r["id"] for r in conn.execute(
        "SELECT id FROM issue_task WHERE state<>'done' AND wait_since<>'' AND archived_until<=?", (today,))}


def recheck_to_notify(conn, last, today):
    """08:30 폰 알림에 담을 챙길 차례 행(이슈 #20147, 규칙 파) — 다시 챙길 날이 마지막으로 보낸 날(`last`) 뒤이고 오늘이거나
    지났고 닫히지 않은 것을 목록 차례(`recheck.order_key`)로. 관제소가 며칠 꺼져 있었어도 그사이 돌아온 것을 모두 담고, 앞서 담은
    것은 챙기지 않았어도 다시 안 담는다. `last` 가 비면(처음) 돌아온 것을 모두 담는다."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, state, archived_until, wait_since, wait_note FROM issue_task"
        " WHERE state<>'done' AND wait_since<>'' AND archived_until<=? AND (?='' OR archived_until>?)",
        (today, last or "", last or ""))]
    return sorted(rows, key=lambda r: recheck.order_key(recheck.due(r, today), r["id"]))


def resv_set(conn, iid, at, cond, *, commit=True):
    """장부 없는 예약을 적는다(이슈 #20018) — 세 칸을 한 번에 쓰고 `resv_woke` 는 비운다. 썼으면 True, 정규형 날짜가 아니거나 없는
    이슈면 False. 걸어도 되는 이슈와 날짜인지는 부르는 쪽이 본다. 때는 날짜(옛 꼴)나 `YYYY-MM-DDTHH:MM` 둘 다 받는다 —
    합치기·상태 되돌리기가 옛 값을 다시 쓴다(이슈 #20485 3-2)."""
    if not (_is_day(at) or _is_stamp(at)):
        return False
    cur = conn.execute("UPDATE issue SET resv_at=?, resv_cond=?, resv_woke='', updated=? WHERE id=?",
                       (at, cond or "", _now(), int(iid)))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def resv_clear(conn, iid, *, at=None, commit=True):
    """장부 없는 예약을 비우고 앞 값 `(날짜, 조건)` 을 준다. 없었으면 아무것도 안 쓰고 None. 읽은 그 날짜일 때만 비운다 — 둘이 함께
    부르면 한쪽만 값을 받고, 그새 다시 잡은 예약은 안 지운다. `at` 을 주면 예약이 그 날짜일 때만이다."""
    r = conn.execute("SELECT resv_at, resv_cond FROM issue WHERE id=? AND resv_at<>''", (int(iid),)).fetchone()
    if r is None or (at is not None and r["resv_at"] != at):
        return None
    cur = conn.execute("UPDATE issue SET resv_at='', resv_cond='', resv_woke='', updated=? WHERE id=? AND resv_at=?",
                       (_now(), int(iid), r["resv_at"]))
    if commit:
        conn.commit()
    return (r["resv_at"], r["resv_cond"]) if cur.rowcount else None


def resv_woke(conn, iid, at, why, *, commit=True):
    """`at` 예약을 깨웠는데 안 뜬 까닭을 적는다 — 그 날짜가 그대로일 때만. 적었으면 True."""
    cur = conn.execute("UPDATE issue SET resv_woke=?, updated=? WHERE id=? AND resv_at=?", (why, _now(), int(iid), at))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def set_sched(conn, iid, mode):
    """일정제외/복귀. mode: '' = 자동 편성, 'off' = 제외. 밖은 False."""
    if mode not in SCHED_MODES:
        return False
    conn.execute("UPDATE issue SET sched=? WHERE id=?", (mode, iid))
    conn.commit()
    return True


def unpin_chain(conn, iid, *, commit=True):
    """행 고정 해제 — `iid` 를 진 목록 행의 고정 구성원(`row_members`)을 전부 풀고 `{번호: 풀기 전 pin_rank}` 를 돌려준다(이슈 #20061).
    `commit=False` 면 커밋하지 않는다 — 옮기기(`mineact`)가 갈래·고정·기록 줄을 한 트랜잭션으로 묶는다(이슈 #20152).

    고정은 행 단위로 보인다(접힌 구성원 하나라도 고정이면 그 행이 고정) — 표시 이슈만 풀면 접힌 구성원의 고정 때문에 행이 고정
    구획에 남는다. 사슬의 다른 열린 이슈는 제 행이 있어 그 고정은 건드리지 않는다(이슈 #20653). 목록 시트(`issues.handle_pin` `on=0`), 대화 ⋮(`talkacts.pin`)가 이
    함수 하나를 부른다 — 규칙을 한 곳에 둬 입구들이 다르게 풀지 않게 한다. 돌려준 차례는 되돌리기(다시 고정)가 싣는다."""
    ranks = {}
    for m in row_members(conn, iid):
        if m["pinned"]:
            ranks[m["id"]] = m["pin_rank"]
            set_pinned(conn, m["id"], 0, commit=commit)
    return ranks


def set_pinned(conn, iid, flag, *, commit=True):
    """PIN 토글(이슈 #70 8항). 반영은 `/issues` 렌더 계층에서만 한다 —
    `_ORDER` 에 넣지 않는 것이 계약이다: 그 정렬은 plan 예측 큐 같은 여러 화면이
    함께 쓰는데, PIN 이 rank("내가 옮긴 순서") 위로 끼어들면 일정 캐스케이드가
    화면마다 다른 순서를 말하게 된다. updated 는 안 건드린다(reorder 와 같은
    이유 — 핀만 꽂았는데 4주+ 정체 표식이 리셋되면 안 된다).

    고정 순서(이슈 #20011): 새로 고정하면 고정 구획 **끝**에 붙는다(`pin_rank` = 고정 이슈 최댓값 + 1). 이미 고정이면
    자리를 그대로 둔다 — 두 번 눌렀다고 맨 뒤로 밀리면 사람이 끌어 둔 차례가 깨진다. 해제하면 `pin_rank` 도 지운다.
    `commit=False` 면 커밋하지 않는다(`unpin_chain` 과 같은 까닭, 이슈 #20152)."""
    if flag:
        cur = conn.execute(
            "UPDATE issue SET pinned=1, pin_rank=(SELECT COALESCE(MAX(pin_rank), 0) + 1 FROM issue WHERE pinned=1)"
            " WHERE id=? AND pinned=0", (iid,))
        if not cur.rowcount:
            cur = conn.execute("SELECT 1 FROM issue WHERE id=?", (iid,))
            found = cur.fetchone() is not None
            if commit:
                conn.commit()
            return found
    else:
        cur = conn.execute("UPDATE issue SET pinned=0, pin_rank=NULL WHERE id=?", (iid,))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def set_pin_rank(conn, iid, rank, *, commit=True):
    """고정 이슈의 `pin_rank` 만 정한다(이슈 #20061) — 고정 해제가 지운 끌기 차례를 되돌리기가 다시 실어 보낼 때 쓴다.
    고정이 아닌 이슈는 건드리지 않는다(False). `updated` 는 안 건드린다(`set_pinned` 와 같은 까닭). `commit=False` 는
    `set_pinned` 와 같다."""
    cur = conn.execute("UPDATE issue SET pin_rank=? WHERE id=? AND pinned=1", (int(rank), iid))
    if commit:
        conn.commit()
    return cur.rowcount == 1


def pin_order(conn, ids):
    """고정 구획 끌기 저장(이슈 #20011) — ids(정수 또는 십진 문자열)가 말하는 새 차례로 **그 고정 이슈들의 자리만** 바꾼다.

    ids 는 화면 행의 이슈 번호다. 접힌 행은 접힌 구성원이나 표시 이슈 어느 쪽이 와도 된다 — 각 id 를 그 이슈를 진 행(`row_index`)으로
    바꿔 차례를 매기고(먼저 나온 것이 이긴다), `pinned=1` 인 이슈 가운데 그 행이 차례에 있는 것이 대상이다.
    그래서 접힌 구성원만 고정이어도 그 구성원이 자리를 받는다(`collapse_chains` 의 `_pin_rank` 가 고정 구성원의
    최솟값을 읽는다).

    **1..N 으로 다시 매기지 않는다.** 화면에 안 실린 고정(거른 흐름 조각 `?q=`, 끌 수 없는 완료 행,
    보관 중인 고정)이 있어서, 다시 매기면 그 이슈들과 같은 번호가 생겨 차례가 섞인다(A1 B2 C3 D4 에서 C·D 만 보이는 채로 D 를
    C 위로 끌면 {A1,B2,C2,D1} — 리뷰 실측). 그래서 대상들이 지금 가진 pin_rank 값들을 정렬해 새 차례대로 되나눠 준다. NULL 인
    대상(옛 고정)은 지금 최댓값 + 1, + 2 … 자리를 새로 받는다. 대상 밖 고정과 고정이 아닌 이슈는 건드리지 않는다.

    `rank`(손순서)·`updated` 는 건드리지 않는다 — reorder 와 같은 이유. 검증도 reorder 와 같다: 비십진·중복·빈 목록은
    통째로 False(아무것도 안 바꿈)."""
    clean = []
    for x in ids:
        s = str(x)
        if not s.isdecimal():
            return False
        clean.append(int(s))
    if not clean or len(set(clean)) != len(clean):
        return False
    at = row_index(conn)
    pos = {}
    for iid in clean:
        pos.setdefault(at.get(iid, iid), len(pos) + 1)
    pinned = conn.execute("SELECT id, pin_rank FROM issue_task WHERE pinned=1").fetchall()
    top = max((r["pin_rank"] for r in pinned if r["pin_rank"] is not None), default=0)
    targets = []
    for r in pinned:
        n = pos.get(at.get(r["id"], r["id"]))
        if n is not None:
            targets.append((n, pin_key(r), r["id"], r["pin_rank"]))
    slots = sorted(t[3] for t in targets if t[3] is not None)
    slots += [top + k for k in range(1, 1 + sum(1 for t in targets if t[3] is None))]
    for slot, (_n, _k, iid, _old) in zip(slots, sorted(targets)):
        conn.execute("UPDATE issue SET pin_rank=? WHERE id=?", (slot, iid))
    conn.commit()
    return True


def _backfill_pin_rank(conn):
    """pin_rank 칸을 처음 덧붙인 순간 한 번 — 이미 고정된 이슈(옛 고정)에 지금 목록 차례(`_ORDER`)대로 1..N 을 매긴다
    (이슈 #20011). 비워 두면 옛 고정끼리의 차례가 화면마다 제 정렬을 따라(상태별 목록은 rank, 차례별 보기는 흐름 행 차례)
    두 화면이 다른 차례를 보인다. 칸을 더한 접속만 부른다(경합으로 남이 먼저 더했으면 그쪽이 채웠다)."""
    ids = [r[0] for r in conn.execute("SELECT id FROM issue WHERE pinned=1 AND pin_rank IS NULL" + _ORDER)]
    for n, iid in enumerate(ids, 1):
        conn.execute("UPDATE issue SET pin_rank=? WHERE id=?", (n, iid))


def fill_asker(conn):
    """누가 바랐나 칸의 빈 값 행을 채운다(이슈 #20259 설계 4.2) — 채운 수. 칸을 처음 덧붙인 접속이 한 번 부른다(`_migrate`).

    규칙은 만들 때와 같은 `asker_of` 이고 재료는 지금 남은 칸(`src_kind`·`src_mid`·`parent_id`·`src_session`·`from_id`, 세션 붙음)
    이다. 지난 요청이 사람 손이었는지는 기록이 없어 `by_hand=False` 로 부른다. 부모가 빈 값이면 부모부터 구한다 — 부모 번호가
    자식보다 큰 사슬이 있다. 부모 순환은 거기서 멈추고(빈 값 부모 = `me`) 모두 채운다. `_migrate`·`connect` 는 커밋하지
    않으므로 채운 것이 있으면 여기서 커밋한다.

    조각(`idea`)도 채운다 — `create` 가 조각에도 적으니 모집단은 표 전체다. 재료 칸은 `SELECT *` 로 읽어 없으면 빈 값으로 본다:
    시험이 옛 DB 를 흉내 내며 출처 칸을 뺀 채 이 칸만 붙이는 갈래가 있다(실제 기동은 같은 고리가 그 칸들을 먼저 붙인다)."""
    blank = {r["id"]: r for r in conn.execute("SELECT * FROM issue WHERE asker=''")}

    def col(r, name):
        return r[name] if name in r.keys() else None

    done = set()
    for iid in sorted(blank):
        path, seen, cur = [], set(), iid
        while cur in blank and cur not in done and cur not in seen:
            path.append(cur)
            seen.add(cur)
            cur = col(blank[cur], "parent_id")
        for x in reversed(path):
            r = blank[x]
            to = asker_of(conn, src_kind=col(r, "src_kind") or "direct", src_mid=col(r, "src_mid") or "",
                          parent_id=col(r, "parent_id"), src_session=col(r, "src_session") or "",
                          from_id=col(r, "from_id"), by_hand=False, new_id=x, tags=col(r, "tags") or "")
            conn.execute("UPDATE issue SET asker=? WHERE id=?", (to, x))
            done.add(x)
    if done:
        conn.commit()
    return len(done)


def pin_key(row):
    """고정 구획 정렬 열쇠(이슈 #20011, 순수) — 접힌 행은 `_pin_rank`(고정 구성원 최솟값), 아니면 `pin_rank`.

    NULL(옛 코드가 꽂은 고정)은 **앞**에 선다 — 새 고정은 지금 최댓값 + 1 로 끝에 붙는데(`set_pinned`), NULL 을 끝에
    두면 새 고정이 옛 고정들 위로 뛰어오른다(라이브 실측: 옛 #6·#11 뒤에 #5 를 고정하자 5, 11, 6). 안정 정렬과 함께
    쓴다 — 같은 값(옛 고정끼리)이면 기존 차례(rank 계약) 그대로다."""
    r = row["_pin_rank"] if "_pin_rank" in row.keys() else row["pin_rank"] if "pin_rank" in row.keys() else None
    return (r is not None, r or 0)


def set_plan_days(conn, iid, days):
    """수동 기간(일). None = 해제(자동 계산 복귀). 범위 밖·비수치는 False."""
    if days is not None:
        try:
            days = float(days)
        except (TypeError, ValueError):
            return False
        if not (PLAN_DAYS_MIN <= days <= PLAN_DAYS_MAX):
            return False
    conn.execute("UPDATE issue SET plan_days=? WHERE id=?", (days, iid))
    conn.commit()
    return True


def plan_rows(conn, done_since):
    """일정 화면의 세 절 — (실적, 예측 큐, 미지정). SQL 은 여기(tracker) 한
    곳에 둔다. 실적 = done_since 이후 완료(오름차순 — 시간이 왼→오른쪽으로
    흐르는 화면이라 목록도 그 순서가 맞다). 예측 큐 = open·doing 이면서 제외도 예약도
    아님, 정본 정렬(rank 우선). 미지정 = 일정제외, 보류(hold), 예약(`reserve.row_date`, 이슈 #20018) — 보류와 예약은
    이미 '지금 안 한다'를 말하므로 편성에 안 태운다(넣으면 몇 주 뒤 할 일이 용량을 먹어 뒤 막대를 다 민다). 요건(`is_req`)은
    두 절 모두에서 뺀다(이슈 #1556) — 요건의 일은 달린 이슈에 있어, 요건까지 세면 용량을 두 번 쓴다."""
    import reserve     # 지연 import — reserve 가 tracker 를 싣는다
    done = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state='done' AND done_at>=?"
        " ORDER BY done_at ASC", (done_since,))]
    # 보관분은 예측 큐에서 뺀다(이슈 #712) — 안 빼면 지금 안 하기로 한 일이
    # 일정 용량을 먹어 뒤의 모든 블록을 밀어낸다.
    #
    # **미지정 절로 옮기지도 않는다**(사용자 결정). 보관의 기본값은 "안
    # 보인다"이지 "다른 칸에 선다"가 아니다 — 미지정은 사람이 일정에서 뺀
    # 것(`sched='off'`)과 보류·예약을 담는 칸이라, 보관분이 거기 서면 화면이
    # 보관을 일정제외의 사촌으로 말하게 된다. 보관분을 보는 자리는 보관함
    # 하나다(`list_issues(archived=True)`). 그래서 절이 두 칸을 가르기 앞에 붙는다 —
    # 보류는 보관과 배타가 아니어서, 큐에만 걸면 보류인 채 보관한 행이 정확히 미지정 절로 흘러든다.
    # `done`(실적)은 안 건드린다 — 지나온 기록이라 가리면 총계가 갈린다.
    arch, arch_day = archive_visible()
    queue, off = [], []
    for r in conn.execute("SELECT * FROM issue_task WHERE state IN ('open','doing','hold')"
                          " AND is_req=0" + arch + _ORDER, (arch_day,)):
        r = dict(r)
        (off if r["state"] == "hold" or r["sched"] == "off" or reserve.row_date(r) else queue).append(r)
    return done, queue, off


def row_by_source_any_kind(conn, source):
    """`source` 가 같은 행의 `id`·`state` — 부류와 무관하게(조각 `idea` 도). 유니크 색인(`source<>''`)이 부류를 안 가리므로
    같은 열쇠의 겹침을 알아보려면 뷰가 가린 행도 봐야 한다(이슈 #20434 판 2 — 조각으로 바뀐 도구 이슈). 없으면 None."""
    return conn.execute("SELECT id, state FROM issue WHERE source=?", (source,)).fetchone() if source else None


def by_source_prefix(conn, prefix):
    """'meeting:<mid>#' 로 시작하는 것 → {source: id}."""
    rows = conn.execute("SELECT id, source FROM issue_task WHERE source LIKE ?",
                        (prefix + "%",))
    return {r["source"]: r["id"] for r in rows}


# ------------------------------------------------------------ 계보(이슈 #30)
# 시작점(root)은 parent_id 를 따라 올라가 계산한다. root_id 이중 저장은 안
# 둔다 — 사슬이 세션 몇 번 규모라 걷기 비용이 없고, 이중 저장 정합 관리를
# 피한다(이슈 #30 설계 1항).

def chain_root_id(conn, iid):
    """parent_id 를 따라 올라간 시작점 id. 순환·끊긴 참조(수동 조작)는 그
    자리에서 멈춰 현재 id 를 시작점으로 본다 — 걷기가 무한루프·없는 행 참조로
    죽으면 목록 전체가 죽는다(행 단위 격리와 같은 원칙). 일반 대화(`CHAT_KIND`)는
    시작점이 못 된다 — 거기까지 올라가면 접힌 목록(`collapse_chains`)의 표시 행이
    이슈가 아닌 대화로 바뀐다."""
    seen = {iid}
    cur = iid
    while True:
        r = conn.execute("SELECT parent_id FROM issue WHERE id=?",
                         (cur,)).fetchone()
        if r is None or r["parent_id"] is None or r["parent_id"] in seen:
            return cur
        p = r["parent_id"]
        up = conn.execute("SELECT kind FROM issue WHERE id=?",
                          (p,)).fetchone()
        if up is None or up["kind"] == CHAT_KIND:
            return cur
        seen.add(p)
        cur = p


def chain_of(conn, iid):
    """iid 가 속한 사슬 전체 — 시작점부터의 행 목록. parent_id 스키마는 갈래
    (한 부모에 자식 여럿)를 막지 않으므로, 갈래가 생기면 id 순 깊이 우선으로
    편평하게 나열한다(상정 경로는 사슬이라 대개 일렬이다)."""
    out, seen = [], set()

    def walk(cid, depth):
        if cid in seen:
            return
        seen.add(cid)
        row = get(conn, cid)
        if row is None:
            return
        # 트리 표현용 깊이(root=0) — 계보 카드·펼친 목록이 들여쓰기에 쓴다.
        row["_depth"] = depth
        out.append(row)
        for r in conn.execute(
                "SELECT id FROM issue_task WHERE parent_id=? ORDER BY id", (cid,)):
            walk(r["id"], depth + 1)

    walk(chain_root_id(conn, iid), 0)
    return out


def split_rows(chain, today):
    """사슬 구성원 [{id, state, kind, archived_until}] → 목록에 제 행으로 설 구성원 id(오름차순). 순수.

    **접는 것은 닫힌 이슈뿐이다**(이슈 #20653) — 열린 이슈는 저마다 한 행이고, 첫 id 가 닫힌 구성원을 진다. 하나로 접으면 행의 번호·제목·단계는
    한 이슈 것인데 꼬리는 다른 이슈의 세션을 말하고, 일하는 이슈가 목록 어디에도 안 선다. 다 닫혔으면 시작점 하나. 보관 중인 것과 조각·일반
    대화는 제 행이 없다(보통 이슈가 하나도 안 열렸을 때만 가장 이른 것이 선다). 열린 것이 모두 보관 중이면 사슬이 통째로 치워진 것이라 빈 목록이다."""
    live = [m for m in chain if m["state"] != "done"]
    if not live:
        return [chain[0]["id"]]
    shown = [m for m in live if not (m["archived_until"] or "") > today]
    return (sorted(m["id"] for m in shown if m.get("kind") not in HIDDEN_KINDS)
            or sorted(m["id"] for m in shown)[:1])


def detached(chain, pending, today):
    """사슬에서 떼어 내 제 행 하나로 서는 처음 이슈 id 집합 — 닫혔는데 일이 안 끝났고(`pending`, 일 색인의 판정) 열린 이슈 행 뒤에 접힐 것(이슈 #20134
    판단 41). 다 닫힌 사슬의 표시 행이 바로 그 이슈면 따로 떼지 않고, 조각·일반 대화와 보관 중인 것은 행이 없다. 순수."""
    if not pending:
        return frozenset()
    own = split_rows(chain, today)
    return frozenset(m["id"] for m in chain if m["id"] in pending and m["state"] == "done" and m["id"] not in own
                     and m.get("kind") not in HIDDEN_KINDS and not (m["archived_until"] or "") > today)


def row_index(conn):
    """{이슈 id: 그 이슈를 진 목록 행의 이슈 id} — `collapse_chains` 가 세우는 행과 같은 자(`split_rows`·`detached`). 목록에 행이 없는 사슬(열린 것이
    모두 보관 중)은 시작점으로 묶는다. 고정 차례 끌기처럼 여러 행의 구성원을 한 번에 보는 동작이 읽는다. 일 색인(`workspan.index`)을 한 번
    읽어 라이브 자료(이슈 3,200건)에서 45ms 쯤이다 — 행 하나만 보면 `row_members` 가 1ms 다(이슈 #20657)."""
    import workspan      # 함수 안 — workspan 이 이 모듈을 싣는다
    pending = workspan.pending_ids(workspan.safe_index(conn, "tracker.row_index"))
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT id, state, kind, archived_until FROM issue_task ORDER BY id")}
    chains = {}
    for iid, (root, _state, _at) in chain_index(conn).items():
        chains.setdefault(root, []).append(iid)
    today, out = today_str(), {}
    for root, ids in chains.items():
        chain = [rows[root], *(rows[i] for i in ids if i != root)]
        own, alone = split_rows(chain, today), detached(chain, pending, today)
        rest = own[0] if own else next((m["id"] for m in chain if m["id"] not in alone), root)
        for i in ids:
            out[i] = i if i in own or i in alone else rest
    return out


def row_part(chain, iid, today, alone=frozenset()):
    """사슬 구성원 행들 가운데 `iid` 를 진 목록 행의 몫 — 열린 이슈면 자기(첫 열린 이슈면 접힌 것까지), 접힌 이슈면 그것을 진 행의 몫. `alone`(`detached`)에
    든 처음 이슈는 자기뿐이고 다른 행의 몫에 안 든다(이슈 #20657). 순수."""
    others = set(split_rows(chain, today)[1:]) | alone
    return [m for m in chain if (m["id"] == iid if iid in others else m["id"] not in others)]


def row_members(conn, iid):
    """`iid` 를 진 목록 행의 구성원 행들(`row_part`) — 사슬의 다른 열린 이슈와, 떼어 낸 처음 이슈(`detached`)는 제 행이 지니 뺀다."""
    import workspan      # 함수 안 — workspan 이 이 모듈을 싣는다
    chain, today = chain_of(conn, iid), today_str()
    return row_part(chain, iid, today, detached(chain, workspan.pending_in(conn, chain), today)) if chain else []


def chain_index(conn):
    """{이슈 id: (사슬 시작점 id, state, done_at)} — 쿼리 1회(작업 흐름 목록, 이슈 #1082).

    `chain_root_id` 를 행마다 부르면 이슈 수만큼 걷기 쿼리가 는다. 여기서는 (id, parent_id) 를 한 번 읽어
    파이썬에서 같은 규칙으로 걷는다 — 순환·끊긴 참조는 그 자리에서 멈춰 현재 id 를 시작점으로 본다.
    `issue_task` 뷰를 읽으므로 조각(kind='idea')은 구성원이 아니다(`chain_of` 가 자식을 그 뷰에서 찾는 것과
    같다). 조각이 이슈의 부모인 사슬은 없다고 본다 — 있다면 그 이슈에서 멈춘다(`chain_root_id` 는 조각까지 걷는다)."""
    return dict(onelook.once("chain_index", lambda: _chain_index(conn)))


def _chain_index(conn):
    rows = {r["id"]: (r["parent_id"], r["state"], r["done_at"])
            for r in conn.execute("SELECT id, parent_id, state, done_at FROM issue_task")}
    out = {}
    for iid, (_p, state, done_at) in rows.items():
        seen, cur = {iid}, iid
        while True:
            p = rows[cur][0]
            if p is None or p in seen or p not in rows:
                break
            seen.add(p)
            cur = p
        out[iid] = (cur, state, done_at)
    return out


def recent_done(conn, limit):
    """닫힌 시각이 늦은 순으로 닫힌 이슈 행 `limit` 개 — 보관분은 뺀다(작업 흐름 「최근 끝남」, 이슈 #1116).
    `list_issues` 는 열린 것 먼저에 개수 상한이 있어 오래된 이슈가 최근에 닫히면 빠질 수 있다."""
    clause, today = archive_visible()
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state='done' AND done_at IS NOT NULL" + clause
        + " ORDER BY done_at DESC, id DESC LIMIT ?", (today, int(limit)))]


def latest_report_ids(conn, ids):
    """{이슈 id: 최신 리포트 id} 일괄 조회 — `latest_verdicts_map` 과 같은 계약(쿼리 1회)."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    return {r["issue_id"]: r["m"] for r in conn.execute(
        f"SELECT issue_id, MAX(id) m FROM issue_report WHERE issue_id IN ({ph}) GROUP BY issue_id", ids)}


def is_outside(row):
    """판 밖 후속 표식(`OUTSIDE_TAG`)이 붙은 행인가 — 토큰 전체 비교라 `판밖발사` 는 아니다."""
    return OUTSIDE_TAG in ((row["tags"] if row else "") or "").split(",")


def track_root_id(conn, iid):
    """iid 트랙의 시작점 — 자신부터 부모 쪽으로 올라가 처음 만나는 판 밖 후속(`OUTSIDE_TAG`), 없으면 사슬 시작점(이슈 #1799).
    걷기 방어는 `ancestor_ids` 의 것을 그대로 쓴다."""
    ids = [iid, *ancestor_ids(conn, iid)]
    for i in ids:
        if is_outside(conn.execute("SELECT tags FROM issue WHERE id=?", (i,)).fetchone()):
            return i
    return ids[-1]


def track_of(conn, iid):
    """iid 가 속한 트랙 — `chain_of` 와 같은 꼴(시작점부터 id 순 깊이 우선, `_depth` 는 트랙 시작점이 0)이되, 시작점은
    `track_root_id` 이고 판 밖 후속 표식이 붙은 자식으로는 내려가지 않는다 — 그 자식은 제 트랙을 시작한다(이슈 #1799).
    판 밖 후속이 하나도 없는 사슬에서는 `chain_of` 와 같은 목록이다. 사슬 표시(`open_chain_members`)는 이 걷기를 안 쓴다 —
    판 밖 후속도 계보로는 같은 사슬이다."""
    out, seen = [], set()

    def walk(cid, depth):
        if cid in seen:
            return
        seen.add(cid)
        row = get(conn, cid)
        if row is None:
            return
        row["_depth"] = depth
        out.append(row)
        for r in conn.execute(
                "SELECT id, tags FROM issue_task WHERE parent_id=? ORDER BY id", (cid,)):
            if not is_outside(r):
                walk(r["id"], depth + 1)

    walk(track_root_id(conn, iid), 0)
    return out


def open_track_members(conn, iid):
    """iid 트랙에서 미완(state != done)인 **다른** 이슈 행들(이슈 #1799) — 「이 판 다음에 남은 몫」을 묻는 자리(다음 판·완주
    판정)가 쓴다. 사슬 진행 표시는 `open_chain_members` 다."""
    return [r for r in track_of(conn, iid)
            if r["id"] != iid and r["state"] != "done"]


def open_chain_members(conn, iid):
    """iid 사슬에서 미완(state != done)인 **다른** 이슈 행들. 완료 이슈 곁에
    "사슬은 아직 진행 중"을 표시할 근거 — 인계 모델에서 개별 이슈의 done 은
    그 판이 닫혔다는 뜻일 뿐이라, 열린 후속이 남았는지는 따로 보여야
    '완료처럼 보이는 안 끝난 작업' 혼란이 안 생긴다. 사슬 없는 이슈는 빈 목록."""
    return [r for r in chain_of(conn, iid)
            if r["id"] != iid and r["state"] != "done"]


# ------------------------------------------------------- 결정 로그(이슈 #107)

# 세션이 사용자 결정을 요청할 때 쓰는 로그 접두어(발사 프롬프트·세션 관례).
# 전수 점검(2026-08-19) 실측 23건이 전부 이 문자열로 시작했다.
DECISION_PREFIX = "[결정 필요]"

# 이월 접두 — 실데이터에 3중(`(#212 이월) (#210 이월) (#209 이월)`)이 있다.
_CARRY_RE = re.compile(r"^\s*\(#(\d+)\s*이월\)\s*")
# 기본값 절. 세션 규약은 `기본값(답 없으면):` 하나지만 실측 표기가 여섯
# 갈래라(=, 콜론 없음, 구분자 없음 …) 넓게 받는다. 규약을 조여도 안 없어진다
# — 2026-09-07 로그에도 편차가 있다.
_DEFAULT_RE = re.compile(
    r"기본값\s*(?:\(답\s*없으면\))?\s*[:：=]\s*(.*)$"
    r"|기본값\s*\(답\s*없으면\)\s*(.*)$")
# 같은 절이 구분자(`·`·`—`·문장 끝) 바로 뒤에 올 때만. 묶음 물음 이름 속 낱말(`2) 상속 스위치 기본값: 꺼짐 / …`)이
# 앞의 넓은 규칙에 먼저 걸려 그 자리에서 글이 잘렸다(이슈 #1733). 이 꼴을 먼저 찾고 없을 때만 넓은 규칙으로 간다 —
# 넓은 규칙을 조이면 옛 결정 3건(`/ 기본값`·`셋의 기본값(답 없으면)`)이 메모를 잃는다(2026-11-16 결정 2,089건 실측).
_DEFAULT_SEP_RE = re.compile(r"(?:^|(?<=[·—.。;]))\s*(?:" + _DEFAULT_RE.pattern + ")")


def default_clause(t):
    """기본값 절의 매치 — 구분자 뒤 꼴을 먼저, 없으면 넓은 규칙. 메모는 `group(1) or group(2)`, 없으면 None."""
    return _DEFAULT_SEP_RE.search(t) or _DEFAULT_RE.search(t)
# 선택지 번호 후보. **공백 또는 문자열 시작 뒤에서만** 인정한다 — 커밋 해시
# `(6cb76d46c6)` 나 절 참조 `§9)` 가 선택지로 둔갑해 제목을 자르던 자리다.
# 후보일 뿐이다 — 본문의 `종료코드 1)`·`(테스트 3)` 도 이 꼴이라 어느 후보가
# 보기인지는 `_option_marks` 가 가른다(이슈 #824).
_OPT_RE = re.compile(r"(?:(?<=\s)|^)([1-9])\)\s*")
# 마지막 보기 뒤에 붙는 추천 꼬리(`· 추천 1`). 떼지 않으면 마지막 보기 라벨에
# 섞인다(#803 결정 803.2~803.4 실측).
_RECOMMEND_TAIL_RE = re.compile(r"\s*·\s*추천\s*[:：]?\s*[1-9]\)?\s*$")
# note 안의 선택지 마커 — **맨 앞은 제외한다.** 맨 앞의 `N)` 은 기본값 번호를
# 풀어 쓴 것이고(`기본값(답 없으면): 1) 그대로`), 중간의 `N)` 은 절 뒤에 이어지는
# 새 항목이다. 이 둘을 안 가르면 정상 결정 9건이 자유답변형으로 무너지거나
# (너무 넓게), 절 뒤 항목이 흔적 없이 사라진다(아예 없으면).
_NOTE_ITEM_RE = re.compile(r"(?:(?<=\s))([1-9])\)\s")
_TITLE_MAX = 60


def _trim_title(t, n=_TITLE_MAX):
    """제목을 자르되 괄호를 반쯤 열어 둔 채 끝내지 않는다."""
    t = (t or "").strip()
    if len(t) > n:
        t = t[:n].strip()
    while t.count("(") > t.count(")"):
        i = t.rfind("(")
        if i <= 0:
            break
        t = t[:i].strip()
    return t


def _decision_title(head, whole):
    """첫 경계(— 또는 ·)까지가 제목. 단 **괄호 안의 경계는 경계가 아니다**
    — 괄호 안 삽입구의 em-dash 가 제목을 중간에서 자르던 자리다."""
    depth = 0
    for i, ch in enumerate(head):
        if ch in "([（«":
            depth += 1
        elif ch in ")]）»":
            depth = max(0, depth - 1)
        elif depth == 0 and ch in "—·":
            t = head[:i].strip()
            if t and t.count("(") == t.count(")"):
                return _trim_title(t)
            break
    # 제목이 비지 않는다는 보장은 **여기 하나가 진다.** 본문이 `1) …` 로 바로
    # 시작하면 머리가 비는데, 그때 원문 앞부분으로 흘려 빈 제목을 막는다.
    # 이 폴백을 없애면 목록에서 제목 없는 결정이 생기고, parse_decision 에는
    # 더 이상 그걸 받아 낼 그물이 없다(도달 불가라 2026-09-08 에 걷어냈다).
    return _trim_title(head) or _trim_title(whole)


def _option_marks(body):
    """보기 표지로 쓸 `_OPT_RE` 매치들 — 본문 순서, 번호는 1, 2, 3 … 으로 잇는다.

    후보 가운데 둘은 보기가 아니다(이슈 #824).
    - **열린 괄호를 닫는 `N)`** — `(라우트 2·테스트 3)` 의 `3)` 은 괄호 짝이다.
      괄호 추적은 띄어 쓴 경계(` · `·` — `)에서 놓는다.
    - **1부터 이어지는 사슬 밖의 후보** — 사슬은 `1)` 에서 시작해 다음 번호의
      첫 후보를 차례로 잇는다. 가장 긴 사슬을 고르고, 길이가 같으면 **뒤에서
      시작한 쪽**이다 — 보기 앞 본문의 `종료코드 1)` 은 진짜 `1)` 보다 앞에
      온다. 사슬에 안 든 후보는 앞이면 본문(제목 쪽), 사이면 그 보기 라벨이 된다."""
    cands, depth = [], 0
    for i, ch in enumerate(body):
        if ch in "·—" and body[i - 1:i] == " " and body[i + 1:i + 2] == " ":
            # 띄어 쓴 경계에서 괄호 추적을 놓는다 — 본문의 짝 없는 `(`(깨진
            # 글자 인용 등)가 뒤의 보기 표지를 전부 괄호 짝으로 삼키던 자리다.
            depth = 0
        elif ch in "(（":
            depth += 1
        elif ch in ")）":
            m = _OPT_RE.match(body, i - 1) if i else None
            if m is not None and m.end(1) == i and depth == 0:
                cands.append(m)        # 표지의 `)` 는 괄호 짝이 아니다
            else:
                depth = max(0, depth - 1)
    best = []
    for k, m in enumerate(cands):
        if m.group(1) != "1":
            continue
        chain = [m]
        for n in cands[k + 1:]:
            if int(n.group(1)) == len(chain) + 1:
                chain.append(n)
        if len(chain) >= len(best):
            best = chain
    return best


def _decision_shape(body, note, whole):
    """본문 한 벌 → (제목, 선택지, 기본값번호). `parse_decision` 은 이
    함수를 **한 번만** 부른다 — 기본값 절이 있고 그 절이 꼬리 절로
    판정되면(=`_NOTE_ITEM_RE` 가 안 걸리면) 뗀 판으로 바로 `return` 하고,
    아니면 안 뗀 판으로 딱 한 번 떨어진다. R6 이 두 판을 견주는 결과 기반
    폴백을 뒀던 시절엔 두 번 불렀지만, R8 이 그 폴백을 도달 불가로 판정해
    걷어내며 한 번으로 줄었다(R8 룰링, "코드와 다른 주석은 없앤다")."""
    marks = _option_marks(body)
    head = body[:marks[0].start()] if marks else body
    ends = [m.start() for m in marks[1:]] + [len(body)]
    options = [body[m.end():e] for m, e in zip(marks, ends)]
    if options:
        options[-1] = _RECOMMEND_TAIL_RE.sub("", options[-1])
    options = [o.strip().rstrip(" ·").strip() for o in options]
    options = [o for o in options if o]
    opt = None
    dm = re.match(r"^([1-9])\b", note)
    if dm:
        opt = int(dm.group(1))
    if len(options) < 2:
        # 고를 게 없으면 선택지가 아니다 — 버튼을 그리면 사람이 헛누른다.
        options, opt = [], None
    elif opt is not None and opt > len(options):
        # 번호가 범위 밖이면 버린다. 서술은 남긴다(사람은 읽는다).
        opt = None
    if any(default_clause_leaked(o) for o in options):
        # 기본값 절을 못 떼어 선택지에 샜다 — 구조를 통째로 포기한다.
        options, opt = [], None
    return _decision_title(head, whole), options, opt


# 선택지로 샌 기본값 **절**의 꼴(이슈 #1326). 예전 방어는 「기본값」 낱말만 보여도 구조를 통째로
# 버렸는데, 1326.2 는 첫 선택지가 「발사문 결정마다 기본값 의무」라 선택지가 「현 상태 유지」 하나만
# 남았고 사람이 누른 1 이 「아무것도 안 함」으로 기록됐다. 절은 셋 중 하나다 — 뒤에 `:`·`=` 가 선
# `기본값`(괄호 메모 허용), 경계(`·` `,` `.` `—` `(`) 바로 뒤에 선 `기본값`, `(기본값)` 표지.
# 문장 속 낱말(「코드 기본값이」·「페이지 기본값대로」)은 앞이 경계가 아니라 절이 아니다.
_LEAK_RE = re.compile(r"기본값\s*(?:\([^)]*\))?\s*[:：=]"
                      r"|(?:^|[·,.—(]\s*)기본값(?=\s|[()]|$)")


def default_clause_leaked(option):
    """선택지 글에 기본값 절이 섞였나 — `_decision_shape` 의 방어와 실데이터 불변식이 같이 쓴다."""
    return bool(_LEAK_RE.search(option or ""))


def parse_decision(text):
    """`[결정 필요]` 한 줄 → 구조. **실패를 던지지 않는다.**

    원칙은 정확도가 아니라 *확실할 때만 구조화한다* 이다 — 애매하면 선택지를
    만들지 않고 자유답변형으로 떨어뜨린다. 지저분한 버튼을 폰에 내느니 입력칸이
    낫다. 실데이터 144건 기준 구조화 101 · 자유답변 43 · 선택지 오염 0."""
    raw = (text or "").strip()
    t = raw
    if t.startswith(DECISION_PREFIX):
        t = t[len(DECISION_PREFIX):].strip()
    carried = []
    while True:
        m = _CARRY_RE.match(t)
        if not m:
            break
        carried.append(int(m.group(1)))
        t = t[m.end():]
    m = default_clause(t)
    if m:
        note = (m.group(1) or m.group(2) or "").strip()
        # 절 뒤에 새 항목이 이어지면 이건 꼬리 절이 아니라 항목 안에 박힌
        # '기본값' 이다. 잘라 버리면 그 뒤 선택지가 흔적 없이 사라지는데
        # 제목·기본값은 멀쩡해 **확신 있는 척하는 출력**이 된다.
        # (`_DEFAULT_RE` 가 `(.*)$` 로 끝나 매치는 언제나 하나뿐이다 —
        #  "마지막 매치를 고른다"는 선택지가 애초에 없다.)
        if not _NOTE_ITEM_RE.search(note):
            body = t[:m.start()].strip().rstrip(" ·").strip()
            title, options, opt = _decision_shape(body, note, t)
            return {"title": title, "options": options, "default_opt": opt,
                    "default_note": note, "carried_from": carried,
                    "body": raw}
        # 절이 `1) A 2) 개인 3) ux 만` 처럼 1부터 번호를 잇는 나열이면 물음
        # 여럿의 물음별 기본값이다(이슈 #1222, 1215.4). 안 떼고 내려가면 그
        # 나열이 가장 뒤의 사슬이라 답 묶음이 단추가 된다 — 고를 보기가 아니니
        # 자유답변형으로 둔다. 맨 앞 `1)` 하나뿐인 번호 풀이는 위에서 이미 갔다.
        nm = _option_marks(note)
        if len(nm) >= 2 and nm[0].start() == 0:
            body = t[:m.start()].strip().rstrip(" ·").strip()
            return {"title": _decision_title(body, t), "options": [],
                    "default_opt": None, "default_note": note,
                    "carried_from": carried, "body": raw}
    title, options, opt = _decision_shape(t, "", t)
    return {"title": title, "options": options, "default_opt": opt,
            "default_note": "", "carried_from": carried, "body": raw}


def ancestor_ids(conn, iid):
    """부모 사슬을 위로 걸은 id 목록 — 가까운 부모가 앞, 자신은 제외.
    순환·끊긴 참조(수동 조작)는 그 자리에서 멈춘다(chain_root_id 와 같은
    방어 — 걷기가 죽으면 발사 프롬프트 조립 전체가 죽는다)."""
    out, seen, cur = [], {iid}, iid
    while True:
        r = conn.execute("SELECT parent_id FROM issue WHERE id=?",
                         (cur,)).fetchone()
        if r is None or r["parent_id"] is None or r["parent_id"] in seen:
            return out
        p = r["parent_id"]
        if conn.execute("SELECT 1 FROM issue WHERE id=?",
                        (p,)).fetchone() is None:
            return out
        seen.add(p)
        out.append(p)
        cur = p


def is_user_reply(text):
    """사람 응답인가 — **백필 전용**이다(이슈 #404).

    런타임 판정은 `issue_decision.state` 가 한다. 이 함수는 2026-09-08 이전에
    쌓인 로그를 결정 행으로 옮길 때 "그때 사람이 답했다고 볼 수 있는가" 를
    추정하는 데만 쓴다. 새 코드에서 부르지 마라 — 세션이 답을 대신 옮겨 적으면
    `[` 로 시작해 영원히 미응답으로 보이고(#385), 오입력 한 줄이 앞의 결정을
    전부 응답으로 접기도 한다(#304) — 양방향 오탐이 실증됐다."""
    t = (text or "").strip()
    return bool(t) and not t.startswith("[")


def unanswered_decisions(conn, iid):
    """이 이슈의 미응답 결정(오래된 것부터).

    판정 원천은 `issue_decision.state` 다. 2026-09-08 이전에는 "결정 로그
    뒤에 대괄호로 시작하지 않는 로그가 있는가" 라는 휴리스틱이었는데, 그게
    양방향으로 틀렸다 — 세션이 사용자 답을 옮겨 적으면 `[` 로 시작해 영원히
    미응답(#385)이었고, 오입력 `--help` 한 줄은 앞의 결정을 전부 응답으로
    접었다(#304).

    `body AS text` · `created AS at` 별칭은 **호환 계약**이다. 이 함수의
    소비자 넷(close 게이트·완료 드래그 게이트·이월·재알림)이 옛 로그 행의
    칸 이름으로 읽는다 — 별칭을 지우려면 그 넷을 같은 커밋에서 고쳐라."""
    return conn.execute(
        "SELECT *, body AS text, created AS at FROM issue_decision"
        " WHERE issue_id=? AND state='open' ORDER BY seq", (iid,)).fetchall()


# 판 밖 등록 물음(이슈 #1473) — 「이 발견을 이슈로 등록할까」를 묻는 결정. 발사 지시문이
# `[결정 필요] [판 밖 등록] …` 꼴로 올리게 하고, 그 전부터 쌓인 물음(「[판 밖 발견] … 등록할지
# 정해 주세요」)도 같은 자로 잡는다. diff-report 의 `--next` 거절(`REGISTER_ASK_RE`)과 같은 자다
# — 둘이 갈리면 리포트에서 막힌 물음이 결정으로 와도 닫기 경고가 못 알아본다(그물
# `tests/test_issue1473.py`).
# 묻는 꼴(등록할지·여부·할까)이어야 한다 — 「판 밖」 만으로는 「판 밖 발사 세션이 넘긴 후속도 곧바로
# 띄우나」 같은 설계 물음이, 「등록」 만으로는 「머지 큐에 등록할지」·「단말 등록 여부」(제품 어휘)·「#1501 로
# 등록·발사했다」(보고)가 걸린다(2026-11-05 DB·리포트 실측, 머지 전 리뷰). 그래서 판 밖 문맥이거나 이슈·
# 티켓·후속 바로 뒤의 등록 물음, 판 밖 결정의 선택지 속 등록, 명시 태그 `[판 밖 등록]` 넷만 받는다.
REGISTER_ASK_RE = re.compile(r"\[판\s*밖\s*등록\]|판\s*밖[^\n]*(?:등록\s*(?:할지|할까|여부|하시겠)|1\)[^\n]*등록)|(?:이슈|티켓|후속)[^\n]{0,6}등록\s*(?:할지|할까|여부|하시겠)")


def register_asks(rows):
    """미응답 결정 중 판 밖 등록 물음만 — `unanswered_decisions` 결과를 받는다."""
    return [r for r in rows if REGISTER_ASK_RE.search(r["text"] or "")]


# 「등록」으로 답한 판 밖 등록 물음의 처리 줄(이슈 #1609). #1473 그물은 **답 없는** 물음만 닫기에서 막아,
# 답이 닫기 3~11분 전에 왔는데 세션이 결정을 다시 읽지 않고 닫은 #1595·#1597 다섯 건이 그대로 지나갔다.
# 그래서 「등록」 답마다 이 꼬리표와 결정 주소(`<이슈>.<번호>`)를 함께 적은 로그 줄을 닫기가 찾는다 —
# 등록한 번호(`→ #<N>`)든 등록하지 않기로 한 사유(`→ 안 함: …`)든, 답 뒤에 무엇을 했는지가 이슈에 남는다.
# 새 이슈와 결정을 잇는 칸이 따로 없어(#1593·#1594·#1596 이 각자 다른 꼴로 적었다) 이 한 줄이 그 고리다.
REGISTER_DONE_TAG = "[판 밖 등록 처리]"
# 답의 보기 글(첫 ` — `·`(` 앞)만 본다 — 「2) 기록만 남긴다 — 후속 이슈로 등록되지 않는다」처럼 설명 쪽
# 「등록」을 답으로 읽지 않게. 부정·보류 꼴과 머지 큐 등록은 등록 답이 아니다(2026-11-10 결정 표 실측 보기 글
# 전수 대조 — 「승인하되 머지 등록 전 …」이 걸렸다).
_REGISTER_NEG_RE = re.compile(r"등록\s*(?:안|하지\s*않|되지\s*않|않)|기록만|보류|머지\s*(?:큐에?\s*)?등록")


def is_register_answer(answer):
    """답(보기 글)이 「등록」 쪽인가 — 「1) 후속 이슈로 등록」 예, 「2) 등록하지 않는다」·「기록만」 아니오."""
    label = re.split(r"\s+—\s+|\s*\(", answer or "", maxsplit=1)[0]
    return "등록" in label and not _REGISTER_NEG_RE.search(label)


# 「이 판에서 이어서 고친다」 답(이슈 #1795) — 등록 답처럼 처리 줄을 요구한다. 답만 있고 고친 커밋이 안 남으면
# 그 발견은 「등록」 답이 묻히던 꼴(#1595·#1597)과 똑같이 묻힌다. 부정 꼴(「이 판에서는 하지 않는다」 — 1353.4 답
# 실측)은 뺀다. `is_register_answer` 와 같이 보기 글(첫 ` — `·`(` 앞)만 본다 — 설명 쪽 「이 판에서」를 답으로
# 읽지 않게. 「등록하고 이 판 머지 뒤 바로 띄운다」는 「판」 뒤에 「에」가 없어 여기 안 걸리고 등록 답으로 잡힌다.
# 보기 밖 자유 답도 잡는다 — 「즉시고침」(1003.2 실측)·「바로 고쳐」·「이번 판에서」·「이 판 안에서」. 처리 줄을 하나 더
# 요구하는 쪽(오탐)은 한 줄로 풀리지만, 놓치는 쪽은 그 발견이 묻힌다(리뷰 Minor).
_FIX_HERE_RE = re.compile(r"이\s*판\s*(?:안\s*)?(?:에서|에)|이번\s*판|(?:즉시|바로|곧바로|이어서)\s*(?:고치|고쳐|고침|처리|수리)")
_FIX_HERE_NEG_RE = re.compile(r"않|안\s*(?:한|함|해|고)|말고|미루|미룬|기록만")


def is_fix_here_answer(answer):
    """답(보기 글)이 「이 판에서 고친다」 쪽인가 — 「1) 이 판에서 이어서 고친다」 예, 「이 판에서는 하지 않는다」 아니오."""
    label = re.split(r"\s+—\s+|\s*\(", answer or "", maxsplit=1)[0]
    return bool(_FIX_HERE_RE.search(label)) and not _FIX_HERE_NEG_RE.search(label)


def _answer_label(row):
    """결정 행의 답 글 — 보기 번호가 있으면 그 보기 글이 먼저다(「1.」 같은 맨 숫자 답도 보기로 읽는다)."""
    try:
        opts = json.loads(row["options"] or "[]")
    except ValueError:
        opts = []
    n = row["answer_opt"]
    if isinstance(n, int) and 1 <= n <= len(opts):
        return str(opts[n - 1])
    return row["answer"] or ""


def _needs_done_line(label):
    """처리 줄을 남겨야 하는 답인가 — 「등록」 쪽이거나(#1609) 「이 판에서 고친다」 쪽(#1795)."""
    return is_register_answer(label) or is_fix_here_answer(label)


def unregistered_register_answers(conn, iid):
    """「등록」이나 「이 판에서 고친다」로 답했는데 처리 줄(`REGISTER_DONE_TAG` + `<iid>.<seq>`)이 이 이슈 로그에
    없는 등록 물음. 뒤집힌 결정은 뺀다 — 뒤집은 결정이 대신 처리 줄을 요구한다(이슈 #20794)."""
    rows = conn.execute("SELECT * FROM issue_decision WHERE issue_id=? AND state='answered'"
                        " AND id NOT IN (SELECT did FROM settled WHERE q=0 AND flip_did IS NOT NULL) ORDER BY seq",
                        (iid,)).fetchall()
    rows = [r for r in rows if REGISTER_ASK_RE.search(f'{r["title"] or ""} {r["body"] or ""}')
            and _needs_done_line(_answer_label(r))]
    if not rows:
        return []
    done = "\n".join(t for (t,) in conn.execute(
        "SELECT text FROM issue_log WHERE issue_id=? AND instr(text, ?) > 0", (iid, REGISTER_DONE_TAG)))
    return [r for r in rows if not re.search(rf"(?<![\d.]){iid}\.{r['seq']}(?![\d])", done)]


def last_answer_source(conn, iid):
    """그 이슈에서 가장 늦게 답한 결정의 `answered_by` — 없으면 ''(이슈 #580).

    `state='answered'` 행만 본다. 시각이 같으면 id 가 큰 행이다 — 같은 초에
    사람 답과 자동 확정이 겹칠 수 있다. 보류 해제 tick 이 "마지막 답이 사람
    답인가" 를 가를 때 쓴다(설계서 7절). 세션이 스스로 정한 것
    (`session-decided`)은 물음이 없었으니 세지 않는다(이슈 #20836)."""
    row = conn.execute(
        "SELECT answered_by FROM issue_decision"
        " WHERE issue_id=? AND state='answered' AND COALESCE(answered_by,'')<>'session-decided'"
        " ORDER BY answered_at DESC, id DESC LIMIT 1", (iid,)).fetchone()
    return (row["answered_by"] or "") if row else ""


def upstream_guidance(conn, iid):
    """조상 사슬에서 후속 세션에 아직 유효한 로그만 추린 목록(#107 1항) —
    각 항목은 {issue_id, at, text, by_login}, 가까운 조상 먼저·같은 이슈 안은 최신 먼저.

    선별 대상은 **미응답 [결정 필요]와 처리방향**뿐이다 — 전부 실으면
    프롬프트가 밀린다(상한 재단은 호출자 몫). 부모는 대개 닫혀 있어 열린
    형제 목록(_projects_context)에 안 뜨고, _logs_block 은 자기 로그만 실어
    상류 맥락이 자동으로 닿는 경로가 없었다(#69 실측).

    이슈 #404 이후 `unanswered_decisions` 는 `issue_decision` 행을 낸다 — 그
    `id` 는 결정 자신의 기본키라 `issue_log.id` 와 전혀 다른 채번이다(값이
    겹치면 엉뚱한 로그가 뽑힌다). 로그 행과의 연결은 `log_id` 칼럼이 쥐고
    있으므로 그걸로 골라야 한다. 로그를 다시 훑는(re-walk) 이유는 순서
    계약 때문이다 — `unanswered_decisions` 는 오래된 것부터 내지만, 여기는
    "같은 이슈 안은 최신 먼저" 라 순서 원천이 다르다."""
    out = []
    for aid in ancestor_ids(conn, iid):
        picked = {e["log_id"] for e in unanswered_decisions(conn, aid)}
        for e in logs(conn, aid):
            if e["id"] in picked or e["text"].strip().startswith("처리방향"):
                out.append({"issue_id": aid, "at": e["at"], "text": e["text"], "by_login": e["by_login"]})
    return out


DECISION_STATES = ("open", "answered", "expired", "dropped", "carried")


def is_approve_opts(opts):
    """보기가 둘로 정해진 승인 카드인가(`APPROVE_FIX_LABEL`·`APPROVE_FIX_LAUNCH`·`APPROVE_FIX_THOUGHTS`)."""
    return len(opts) > 1 and opts[1] in (APPROVE_FIX_LABEL, APPROVE_FIX_LAUNCH, APPROVE_FIX_THOUGHTS)


def is_secret_opts(opts):
    """비밀값 카드인가(`SECRET_PUT_LABEL`) — 보기가 둘로 정해졌고 글 답을 받지 않는다."""
    return bool(opts) and opts[0] == SECRET_PUT_LABEL


def is_proof_opts(opts):
    """확인자 카드인가(`PROOF_GO_LABEL`) — 비밀값 카드처럼 보기가 둘이고 글 답을 받지 않는다."""
    return bool(opts) and opts[0] == PROOF_GO_LABEL


def is_page_opts(opts):
    """답을 제 화면에서만 받는 카드인가 — 비밀값 카드와 확인자 카드. 결정 화면과 답 길은 이 카드에 답 칸 대신 그 화면의 링크를 둔다."""
    return is_secret_opts(opts) or is_proof_opts(opts)


def decision_path(row):
    """알림이 데려갈 앱 주소 — 제 화면이 있는 카드(`is_page_opts`)는 그 화면, 그 밖은 결정 화면에서 그 결정이다. `row` 는 `id` 와 `options` 를 든다."""
    opts = decision_options(row)
    head = "/secret/" if is_secret_opts(opts) else "/proof-ask/" if is_proof_opts(opts) else "/decisions?d="
    return f"{head}{row['id']}"


def page_answer_ok(opts, opt, answer):
    """제 화면이 있는 카드(`is_page_opts`)의 답으로 받아도 되는 꼴인가 — 관제소(`secretask`·`proofask`)가 적는 두 답뿐이다. 팀 서버가 다른
    글을 이 자로 거절한다."""
    heads = (SECRET_IN, SECRET_OUT) if is_secret_opts(opts) else (PROOF_IN, PROOF_OUT)
    return any(opt == n and (answer or "").startswith(head) for n, head in enumerate(heads, 1))


def decision_options(row):
    """options JSON → 목록. 깨진 값은 빈 목록으로 접는다 — 결정 자체를
    못 읽는 것보다 선택지 없는 자유답변형으로 보이는 편이 낫다. 승인 카드와 제 화면이 있는 카드는 옛 판 팀 서버가 「현 상태 유지」를 붙여
    돌려줘도 보기 둘만 낸다."""
    try:
        v = json.loads(row["options"] or "[]")
    except (ValueError, TypeError):
        return []
    opts = [str(x) for x in v] if isinstance(v, list) else []
    return opts[:2] if is_approve_opts(opts) or is_page_opts(opts) else opts


SEQ_FLOOR = "decision.floor."      # `setting` 의 열쇠 머리. 뒤는 이슈, 값은 그 이슈의 다음 결정이 넘어야 할 `seq` — 묵은 사본으로 켠 관제소가 적는다(`hubturn.skip`)


def add_decision(conn, issue_id, *, log_id=None, title, body,
                 options=(), default_opt=None, default_note="",
                 carried_from=None, at=None, step=""):
    """결정 한 건. seq 는 그 이슈의 MAX(seq)+1 — 삭제·이월로 빈 번호가 생겨도
    되쓰지 않는다(주소 안정성). `step`(이슈 #1024)은 STEPS 중 하나 또는 '' —
    목록 밖 값이면 ValueError."""
    if step and step not in STEPS:
        raise ValueError(f"모르는 단계다: {step!r} — {'·'.join(STEPS)} 중 하나")
    # 이슈 #659 — 어떤 결정이든 사람이 한 번의 클릭으로 끝낼 수 있게 한다.
    # 선택지가 비어도(자유답변형) 붙인다: 답변 폼(꼬리 줄의 선택지 밖 답, `decisions._tail`)이
    # 선택지와 무관하게 항상 그리므로 자유 입력은 그대로 남는다.
    # `default_opt` 는 **건드리지 않는다** — 그 칸이 비어 있어야
    # `_decision_blocks_launch` 가 기한 뒤 발사를 막고 사람에게 넘긴다.
    options = list(options)
    if not (is_approve_opts(options) or is_page_opts(options)) and not any(o.startswith(STATUS_QUO_PREFIX) for o in options):
        options.append(STATUS_QUO_LABEL)
    now = at or _now()
    # 서버 먼저(이슈 #2294 판 C 3.5) — 팀 이슈의 결정은 주소(`404.2`)가 밖으로 나가므로 서버 번호로 먼저 만든다.
    # 못 닿으면 임시 결정이고 주소 `seq` 는 1001 부터다(서버 seq 와 겹치지 않게).
    ts = teamsync_for_issue(conn, issue_id)
    got, seq_floor = None, 0
    if ts is not None:
        values = dict(issue_id=issue_id, log_id=log_id, title=title, body=body, options=options,
                      default_opt=default_opt, default_note=default_note, step=step, carried_from=carried_from,
                      created=now)
        r, req = ts.send_first(conn, "decision", values)
        if r.ok:
            did = ts.apply_decision_created(conn, issue_id, log_id, req, r.body)
            if did is not None:
                return did
        got, seq_floor = ts.frozen(r, req), 1000
    # 유일성은 애플리케이션이 아니라 DB(idx_decision_addr)가 강제한다 — 이
    # 모듈의 docstring 이 스스로 밝히듯 쓰는 주체가 콘솔(웹)·Claude 세션·cron
    # 셋이라, MAX(seq) 조회와 INSERT 사이가 트랜잭션으로 안 묶이면 둘이 같은
    # 순간 같은 번호를 읽어 (issue_id, seq) 가 겹치는 행 두 개가 생긴다.
    # 그러면 decision_by_addr 의 fetchone() 이 한쪽을 조용히 못 찾는다 —
    # 에러가 아니라 주소가 엉뚱한 질문을 가리키는 오답이라 더 위험하다
    # (`source` 유니크 인덱스와 같은 이유, tracker.py 모듈 docstring 참조).
    # 그래서 충돌은 예외로 받아 번호만 다시 읽어 넣는다 — log_id 중복처럼
    # 재시도해도 같은 결과인 충돌과는 구분해야 한다(무한히 같은 값이 나온다).
    for _ in range(5):
        seq = conn.execute(
            "SELECT MAX(?, COALESCE(MAX(seq), 0), COALESCE((SELECT CAST(value AS INTEGER) FROM setting WHERE key=?), 0)) + 1 s"
            " FROM issue_decision WHERE issue_id=?", (seq_floor, f"{SEQ_FLOOR}{int(issue_id)}", issue_id)).fetchone()["s"]
        try:
            cur = conn.execute(
                "INSERT INTO issue_decision (issue_id, log_id, seq, title, body,"
                " options, default_opt, default_note, state, created, carried_from, step)"
                " VALUES (?,?,?,?,?,?,?,?, 'open', ?, ?, ?)",
                (issue_id, log_id, seq, title, body, json.dumps(list(options),
                 ensure_ascii=False), default_opt, default_note, now, carried_from,
                 step))
        except sqlite3.IntegrityError as e:
            if "seq" not in str(e):
                raise          # log_id 중복 등은 재시도해도 같은 결과다
            continue           # 번호만 부딪혔다 — 다시 읽어 넣는다
        _freeze(conn, "decision", cur.lastrowid, got)   # 트리거가 쓴 보낼 칸 줄 — 같은 커밋
        conn.commit()
        return cur.lastrowid
    raise sqlite3.IntegrityError(
        f"issue_decision seq 충돌이 5회 반복됐다 (issue {issue_id})")


# 사람이 그 자리에서 고르지 않은 확정의 `answered_by` 셋 — 되돌림 구역의 자격이다.
UNPICKED_BY = ("default-auto", "session-default", "session-decided")


def decisions(conn, issue_id=None, *, state=None):
    sql = "SELECT * FROM issue_decision"
    where, args = [], []
    if issue_id is not None:
        where.append("issue_id=?")
        args.append(issue_id)
    if state:
        where.append("state=?")
        args.append(state)
    if where:
        sql += " WHERE " + " AND ".join(where)
    return conn.execute(sql + " ORDER BY issue_id, seq", args).fetchall()


def unpicked_answers(conn, since):
    """사람이 그 자리에서 고르지 않고 확정된 결정 가운데 `since` 뒤에 확정된 것(이슈 #20668) — 결정 화면의 되돌림 구역이 읽는다.

    답한 결정은 수천 행으로 쌓이는데 구역에 서는 것은 최근 며칠의 몇 건이라 SQL 에서 거른다."""
    marks = ",".join("?" * len(UNPICKED_BY))
    return conn.execute(f"SELECT * FROM issue_decision WHERE state='answered' AND answered_by IN ({marks}) AND answered_at>=?"
                        " ORDER BY issue_id, seq", (*UNPICKED_BY, since)).fetchall()


def open_decision_counts(conn, *, pending_only=False):
    """이슈 id → 열린 결정 수, 한 쿼리. 이슈 목록 화면이 행마다 `decisions()`
    를 부르면 이슈 수만큼 쿼리가 늘어난다(N+1, `open_blockers_map` 과 같은
    일괄조회 계약 — 이슈 #404 Task 8). `state='open'` 만 세므로 answered·
    expired·dropped·carried 는 배지에 안 잡힌다 — 답할 게 없는 결정까지
    세면 배지가 사람을 빈 화면으로 보낸다.

    팀원 요청 이슈는 「받은 사람이 나이고 `waiting`」일 때만 센다(`askcopy.not_to_answer`) — 물은 사람·볼 수만 있는 사람의 숫자에 남의 물음이 안 든다.

    `pending_only`(이슈 #1936): 밀어 둔 결정을 뺀다 — 작업 흐름 「답하기」 행이 열린 결정이 모두 밀어 둔 것인지 가린다
    (`flow.rows` 의 `pending`). 이슈 목록 알약·작업 흐름 셈은 기본값(밀어 둔 것도 센다)을 쓴다."""
    extra = " AND deferred_at IS NULL" if pending_only else ""
    skip = askcopy.not_to_answer(conn)     # 남의 요청의 물음은 내가 답할 것이 아니다(이슈 #20494 판 2, M-3)
    return {r["issue_id"]: r["n"] for r in conn.execute(
        "SELECT issue_id, COUNT(*) n FROM issue_decision"
        f" WHERE state='open'{extra} GROUP BY issue_id") if r["issue_id"] not in skip}


def open_decision_times(conn):
    """이슈 id → `{"ask": 안 미룬 열린 결정 가운데 가장 오래된 등록 시각, "put": 가장 늦게 미룬 시각}`(없으면 ""), 한 쿼리(이슈 #20762). 이슈 목록이
    「얼마나 기다렸나」와 「언제 미뤘나」를 말하는 재료다. 세는 것은 `open_decision_counts` 와 같다."""
    skip = askcopy.not_to_answer(conn)
    return {r["issue_id"]: {"ask": r["ask"] or "", "put": r["put"] or ""} for r in conn.execute(
        "SELECT issue_id, MIN(CASE WHEN deferred_at IS NULL THEN created END) ask, MAX(deferred_at) put FROM issue_decision"
        " WHERE state='open' GROUP BY issue_id") if r["issue_id"] not in skip}


def defer_decision(conn, did, on, at=None):
    """열린 결정을 밀어 두거나(`on=True`) 되올린다(이슈 #1936). 열린 결정만 바뀐다 — 그새 답했거나 닫혔으면
    False. 이미 그 상태여도 True(되누름은 멱등이다). 되올리면 등록 시각 순서 그대로 제자리로 돌아간다."""
    if on:
        cur = conn.execute(
            "UPDATE issue_decision SET deferred_at=COALESCE(deferred_at, ?) WHERE id=? AND state='open'",
            (at or _now(), did))
    else:
        cur = conn.execute("UPDATE issue_decision SET deferred_at=NULL WHERE id=? AND state='open'", (did,))
    conn.commit()
    return cur.rowcount > 0


def get_decision(conn, did):
    return conn.execute("SELECT * FROM issue_decision WHERE id=?",
                        (did,)).fetchone()


def decision_by_addr(conn, issue_id, seq):
    """CLI 주소 '404.2' 의 해석 자리. 행이 없으면 판 C 의 바꿔 달기 대응표로 한 번 넘긴다 — 임시 결정의 옛 주소
    (`404.1001`)가 알림·로그로 나간 뒤 서버 주소로 바뀌었다(`migrate.mapped_decision`)."""
    sql = "SELECT * FROM issue_decision WHERE issue_id=? AND seq=?"
    r = conn.execute(sql, (issue_id, seq)).fetchone()
    if r is None:
        import migrate  # 함수 안 — migrate 가 tracker 를 싣는다
        new_seq = migrate.mapped_decision(conn, issue_id, seq)
        if new_seq is not None and new_seq != seq:
            r = conn.execute(sql, (issue_id, new_seq)).fetchone()
    return r


def answer_decision(conn, did, *, answer, answer_opt=None, by, at=None,
                    expect_state=None, user=None):
    """`expect_state` 를 주면 `WHERE id=? AND state=?` 로 좁혀, 그 상태가
    아니면(=이미 사람이 답했다) 조용히 실패(False)한다 — 조건 없는 UPDATE 는
    호출자의 SELECT 와 이 UPDATE 사이에 사람이 답해도 그걸 덮어쓴다(이슈
    #404 Ruling R19 — 타이머가 사람 답을 이기면 안 된다). 다른 호출자(HTTP
    답변·되돌림 뒤 재확정·세션 대리기록)는 안 넘기면 기존 무조건 UPDATE
    그대로다 — 그쪽은 사람이 그 순간에 직접 누른 것이라 경합이 없다.

    `answered_user`(팀 콘솔 P3)는 답한 요청의 사람이다 — `user` 를 안 주면 스레드에 심긴 사람(`src_user_now`),
    그것도 없으면 NULL. `by` 의 출처 값은 그대로 쓴다."""
    who = user if user is not None else src_user_now()
    if expect_state is not None:
        cur = conn.execute(
            "UPDATE issue_decision SET state='answered', answer=?, answer_opt=?,"
            " answered_at=?, answered_by=?, answered_user=? WHERE id=? AND state=?",
            (answer, answer_opt, at or _now(), by, who, did, expect_state))
    else:
        cur = conn.execute(
            "UPDATE issue_decision SET state='answered', answer=?, answer_opt=?,"
            " answered_at=?, answered_by=?, answered_user=? WHERE id=?",
            (answer, answer_opt, at or _now(), by, who, did))
    conn.commit()
    return cur.rowcount > 0


def reopen_decision(conn, did, at=None):
    """되돌림. notified_at 도 지운다 — 안 지우면 되돌린 결정이 알림 없이
    1시간 뒤 곧바로 다시 자동 확정된다.

    성공하면 `session_event(kind='decision_reopen')` 도 함께 남긴다 —
    `batch.wake_quiet_decisions` 의 dedup 키가 이 개수로 "몇 번째 라운드"를
    가른다(최종 리뷰 finding 3). notified_at 은 이번 라운드의 깨움이
    **성공한 뒤에만** 채워져 dedup 키를 계산하는 시점(깨움 시도 전)엔 늘
    비어 있으므로 라운드 마커로 못 쓴다 — 되돌림 자체를 세면 서술형
    결정(default_opt 없음, decision_warn 이 아예 안 도는)도 똑같이 라운드가
    갈린다.

    그 답이 준 승인(`launch_ok`)도 거두고, 그 승인으로 머지 큐에 선 요청을 내린다(`launchmode.reopened`, 이슈 #20611).

    팀 이슈의 서버에 간 결정은 되돌리지 않는다(`TeamRecordLocked`, 이슈 #2294 판 C 3.3)."""
    r = conn.execute("SELECT issue_id FROM issue_decision WHERE id=?", (did,)).fetchone()
    if r is not None:
        refuse_team_locked(conn, "issue_decision", r[0], did)
    cur = conn.execute(
        "UPDATE issue_decision SET state='open', answer='', answer_opt=NULL,"
        " answered_at=NULL, answered_by=NULL, answered_user=NULL, notified_at=NULL, deferred_at=NULL WHERE id=?",
        (did,))
    oks = conn.execute("SELECT * FROM launch_ok WHERE did=?", (did,)).fetchall()
    conn.execute("DELETE FROM launch_ok WHERE did=?", (did,))     # 되돌린 답은 승인이 아니다(이슈 #20611)
    if cur.rowcount:
        _event(conn, "decision_reopen", detail=str(did))
    conn.commit()
    if oks:
        import launchmode  # 지연 import — launchmode 가 tracker 를 싣는다
        launchmode.reopened(conn, did, oks)
    return cur.rowcount > 0


def set_decision_state(conn, did, state, *, at=None, expect_state=None, commit=True):
    """`expect_state` 를 주면 `WHERE id=? AND state=?` 로 좁혀, 그 상태가
    아니면(=이미 다른 주체가 상태를 바꿨다) 조용히 실패(False)한다 —
    `answer_decision` 의 `expect_state`(이슈 #404 Ruling R19)와 같은 경합급
    방어다. `decisions.backfill` 이 이걸로 만료 판정을 건다(Ruling R23-2) —
    호출자가 SELECT 로 "아직 open" 을 확인한 뒤 이 UPDATE 를 쏘기까지 사람이
    먼저 답할 수 있고, 조건 없는 UPDATE 는 그 답을 덮어쓴다.

    `commit=False` 는 호출자의 트랜잭션에 묶는다(관리인 닫기의 쓰기 묶음,
    `steward._do_close`)."""
    if state not in DECISION_STATES:
        raise ValueError(f"모르는 결정 상태 {state!r}")
    if expect_state is not None:
        cur = conn.execute(
            "UPDATE issue_decision SET state=? WHERE id=? AND state=?",
            (state, did, expect_state))
    else:
        cur = conn.execute("UPDATE issue_decision SET state=? WHERE id=?",
                           (state, did))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def claim_decision_carried(conn, did, to_id=None, *, commit=True):
    """이월 전 조건부 확정 — `WHERE ... AND state='open'` 로 좁혀, 그 사이
    사람이 답했으면(state 가 이미 'answered' 등) False 를 낸다.

    `issues._carry_decisions` 가 이월할 행을 훑는 시점(`pending` = 게이트가
    읽은 `unanswered_decisions`)과 이 UPDATE 사이에 사람이 답을 달 수 있다
    — 조건 없는 UPDATE 면 그 답을 `carried` 로 덮어써 자식 이슈에 열린
    사본까지 생긴다(이슈 #404 Ruling R22). `answer_decision` 의
    `expect_state="open"`(Ruling R19, 타이머가 사람 답을 이기면 안 된다)와
    같은 경합급 방어를 이월에도 건다. False 를 받은 호출자는 그 행을
    이월하지 않고 건너뛴다 — 사람 답이 이미 서 있다는 뜻이다.

    `to_id` 를 주면 갈 행도 같은 UPDATE 로 잇는다 — 팀으로 올린 결정은 새 행이 먼저 있다(`teampromote.settle_moved`,
    이슈 #20431). `commit=False` 는 부르는 쪽의 트랜잭션에 묶는다."""
    cur = conn.execute(
        "UPDATE issue_decision SET state='carried', carried_to=COALESCE(?, carried_to) WHERE id=? AND state='open'",
        (to_id, did))
    if commit:
        conn.commit()
    return cur.rowcount > 0


def link_decision_carried(conn, did, to_id):
    """claim 이 성공한 뒤에만 부른다 — 새 행의 id 가 그때야 생기므로
    claim(상태 확정)과 link(주소 결속)를 한 UPDATE 로 못 묶는다. claim 이
    이미 그 행을 `carried` 로 독점했으므로 여기는 조건 없이 쓴다."""
    conn.execute("UPDATE issue_decision SET carried_to=? WHERE id=?",
                (to_id, did))
    conn.commit()


def set_decision_carried_from(conn, did, from_id):
    """`carried_from` 을 사후에 잇는다 — 백필의 이월 사슬 접기 전용(이슈
    #404 Task 12, `decisions._fold_carry_chains`). 런타임 이월(`_carry_decisions`)
    은 새 행을 만드는 그 순간 `add_decision(carried_from=...)` 으로 값을
    정하지만, 백필은 이미 각자 따로 만들어진 두 행(옛 사본·최신 사본)을
    사후에 매치해 묶어야 해 UPDATE 가 따로 필요하다. `link_decision_carried`
    가 옛 행의 `carried_to` 를 잇는 짝 함수다."""
    conn.execute("UPDATE issue_decision SET carried_from=? WHERE id=?",
                (from_id, did))
    conn.commit()


def set_decision_options_default(conn, did, options, default_opt):
    """결정 한 건의 선택지와 기본값을 동시에 고친다. 조건부 UPDATE 로
    경합을 막는다 — `WHERE ... AND state='open'` 으로 좁혀, 그 사이
    사람이 답했으면(state 가 이미 'answered' 등) False 를 낸다.

    마이그레이션이 산문 기본값을 선택지로 올리는 것(이슈 #659)과 같은
    사후 보정이 필요한 곳에서 쓴다. JSON 직렬화는 이 함수가 소유한다.
    성공 여부를 반환해, 호출자의 카운트가 실제 쓰기를 따라 간다."""
    import json as json_mod
    cur = conn.execute(
        "UPDATE issue_decision SET options=?, default_opt=?"
        " WHERE id=? AND state='open'",
        (json_mod.dumps(options, ensure_ascii=False), default_opt, did))
    conn.commit()
    return cur.rowcount > 0


def mark_decision_notified(conn, did, at=None):
    """알림이 **실제 도달**했을 때만 부른다(게이트 통과). 조용시간에 막힌
    알림으로 이 값을 박으면 자는 동안 타이머가 돌아 아침에 다 확정돼 있다."""
    cur = conn.execute(
        "UPDATE issue_decision SET notified_at=? WHERE id=? AND notified_at IS NULL",
        (at or _now(), did))
    conn.commit()
    return cur.rowcount > 0


# ------------------------------------------------------- 머지 큐(이슈 #107 6항)

MERGE_STATES = ("waiting", "approved", "running", "merged", "failed",
                "canceled")
# 큐가 아직 놓지 않은 상태 — 같은 브랜치의 중복 등록을 막는 기준이다.
MERGE_OPEN_STATES = ("waiting", "approved", "running")
# 사람이 취소할 수 있는 상태 — running 은 워커가 락을 쥔 채 이미 git 을
# 만지고 있어 취소 대상이 아니다(취소해도 머지가 이미 벌어진다).
MERGE_CANCELABLE_STATES = ("waiting", "approved")
# 머지 워커가 성사를 이슈 로그에 남기는 머리 — 성공 갈래(`merge_worker.process`)와 늦은 확인 갈래(`_late_merged`).
# 받기(`teamapply`)가 남의 PC 의 머지를 이 머리로 알아본다(이슈 #2294 판 5 결함 1) — 글을 바꾸면 둘이 함께 바뀐다.
MERGED_LOG_HEAD = "[머지 완료]"
MERGED_LATE_LOG_HEAD = "[머지 완료(늦은 확인)]"
# 줄 꼴: `<머리> <브랜치> → <기준> [<방식>] (<sha>) — …` — sha 는 짧은 hex 이거나 못 읽은 `?` 다.
_MERGED_LOG_RE = re.compile(
    r"\A(?:" + re.escape(MERGED_LOG_HEAD) + "|" + re.escape(MERGED_LATE_LOG_HEAD) + r") (\S+) → \S+(?: .*?)?"
    r" \(([0-9a-f]{4,40}|\?)\)(?: —|\Z)")


def merged_log(text):
    """머지 워커의 머지 완료 줄이면 (브랜치, sha), 아니면 None(이슈 #2294 판 5 결함 1)."""
    m = _MERGED_LOG_RE.match(text or "")
    return (m.group(1), m.group(2)) if m else None


# 브랜치 이름 허용 형식 — 이 문자열은 git argv 로 들어간다(shell=False 지만
# 옵션으로 읽힐 여지를 여기서 한 번 더 좁힌다: 선두 '-' 금지).
_BRANCH_RE = re.compile(r"\A[A-Za-z0-9][\w./\-]*\Z")


def merge_req_create(conn, issue_id, branch, green, base=None, repo=None, *, executor=None, requested_by=None,
                     head_sha="", pan=0, pc=""):
    """머지 대기 등록. 형식 밖 브랜치·base 와 동일·빈 green(검증 증적)·**같은
    저장소** 같은 브랜치의 열린 중복이면 None — green 을 필수로 받는 이유는
    스키마 주석 참조(리뷰 안 거친 브랜치가 조용히 큐를 타면 게이트가 무너진다).

    `repo` 가 등록 목록(`config.MERGE_REPOS`) 밖이면 **거절한다** — fail-closed.
    모르는 키를 기본값으로 흘려보내면 남의 저장소 브랜치를 EdgeSquare develop
    에서 찾게 되고, 그게 이 판이 고치는 사고(#170)의 모양 그대로다.

    `base` 를 안 주면 그 저장소의 것이다(edge=develop, claude=main). 옛 호출부는
    base 를 아예 안 넘겨 왔고 그 값이 곧 edge 의 develop 이라, 무인자 등록은
    이 변경 전후가 같은 행을 만든다.

    중복 검사를 (repo, branch) 로 좁힌 이유: 두 저장소에 같은 이름 브랜치가
    동시에 살 수 있다 — 이름이 겹친다는 이유로 뒤엣것을 조용히 삼키면, 등록한
    세션은 큐에 들어간 줄 알고 손 머지로 넘어간다(백업이 통째로 빠지는 경로).

    팀 모드(이슈 #1161, preflight F10)는 `executor`(그 요청을 돌릴 실행기)와 `requested_by`(올린 사람 id)를 같이
    적는다. 그때 저장소는 콘솔 등록 표(`repos.get`)의 켜진 행이어야 한다 — 콘솔 머신에 체크아웃이 없어도 된다
    (머지는 그 실행기의 체크아웃에서 한다). 안 주면 지금처럼 `executor` 칸 기본값(`local`)이다.

    `head_sha` 는 등록 때 브랜치 끝이다(이슈 #1539) — 뒤에 오는 등록의 충돌 예측이 이 행을 그 sha 로 쌓는다.

    `pan` 은 이 머지가 끝내는 판 장부의 판 번호다(이슈 #1779, 0 = 없음). 팀 모드 갈래도 같은 칸에 적는다(이슈 #2078).

    `pc` 는 그 브랜치의 워크트리가 있는 PC 다(이슈 #20676, 관제소 PC 면 ''). 부른 명령이 어디 있나로 `merge_queue.caller_pc` 가 정한 값이다 —
    세션 행에서 짐작하면 이름이 같은 남의 브랜치를 올린다."""
    repo = repo or config.MERGE_REPO_DEFAULT
    if executor is not None:
        import repos  # 지연 import — repos 가 tracker 를 쓴다
        reg = repos.get(conn, repo)
        if reg is None or not reg["enabled"]:
            return None
        default_base = reg["base"]
    else:
        spec = config.merge_repo(repo)
        if spec is None:
            return None
        default_base = spec["base"]
    base = base or default_base
    branch = (branch or "").strip()
    # green 은 한 줄로 정규화 — 결정 로그·머지 커밋 제목에 그대로 실린다
    # (다줄이 오면 한 줄 로그 관례가 깨진다, 독립 리뷰 Minor).
    green = " ".join((green or "").split())
    if (not _BRANCH_RE.match(branch) or branch == base or not green):
        return None
    marks = ",".join("?" * len(MERGE_OPEN_STATES))
    if conn.execute(
            f"SELECT 1 FROM merge_request WHERE repo=? AND branch=? "
            f"AND state IN ({marks})",
            (repo, branch, *MERGE_OPEN_STATES)).fetchone():
        return None
    now = _now()
    if executor is None:
        cur = conn.execute(
            "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
            "detail,created,updated,head_sha,pan,pc) VALUES(?,?,?,?,?,'waiting','',?,?,?,?,?)",
            (issue_id, repo, branch, base, green, now, now, head_sha or "", int(pan or 0), pc))
    else:
        cur = conn.execute(
            "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated,"
            "executor,requested_by,pan,pc) VALUES(?,?,?,?,?,'waiting','',?,?,?,?,?,?)",
            (issue_id, repo, branch, base, green, now, now, executor, requested_by, int(pan or 0), pc))
    conn.commit()
    return cur.lastrowid


def merge_req(conn, rid):
    r = conn.execute("SELECT * FROM merge_request WHERE id=?",
                     (rid,)).fetchone()
    return dict(r) if r else None


def merge_reqs(conn, state=None):
    if state:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM merge_request WHERE state=? ORDER BY id DESC",
            (state,))]
    # 부르는 쪽이 행에 칸을 더하기도 한다 — 나눠 쥔 행은 베껴 준다
    return [dict(r) for r in onelook.once("merge_reqs", lambda: [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request ORDER BY id DESC")])]


def merge_counts(conn, since):
    """{저장소 키: (머지된 수, 그중 `since` 뒤에 된 수)} — 머지한 적 있는 저장소만. 빈 저장소 칸은 기본 저장소다. 질의 하나."""
    out = {}
    for r in conn.execute("SELECT COALESCE(NULLIF(repo, ''), ?) AS k, COUNT(*) AS n, SUM(updated >= ?) AS m"
                          " FROM merge_request WHERE state='merged' GROUP BY k", (config.MERGE_REPO_DEFAULT, since)):
        out[r["k"]] = (int(r["n"]), int(r["m"] or 0))
    return out


# ------------------------------------------------- 머지 진행(이슈 #1328 D1·D2)

_PROGRESS_COLS = frozenset({"picked_at", "gate_start_at", "gate_end_at", "finished_at", "gate_where",
                            "gate_profile", "gate_skipped", "gate_ok", "gate_timeout", "gate_note",
                            "verdict_offset"})
_STAGE_COLS = ("seq", "lane", "started_at", "ended_at", "result", "log_offset")
STAGE_RESULTS = ("run", "done", "fail", "close")


def merge_progress_reset(conn, rid, picked_at=None):
    """워커가 요청을 (다시) 집었다 — 진행 행을 이번 처리 하나로 비우고 단계 사건을 지운다. `picked_at` 기본은 지금."""
    now = _now()
    conn.execute("DELETE FROM merge_stage WHERE mr_id=?", (rid,))
    conn.execute(
        "INSERT INTO merge_progress(mr_id, picked_at, updated) VALUES(?,?,?) ON CONFLICT(mr_id) DO UPDATE SET "
        "picked_at=excluded.picked_at, gate_start_at=NULL, gate_end_at=NULL, finished_at=NULL, gate_where='',"
        " gate_profile='', gate_skipped=0, gate_ok=NULL, gate_timeout=0, gate_note='', verdict_offset=NULL,"
        " updated=excluded.updated", (rid, picked_at or now, now))
    conn.commit()


def merge_progress_set(conn, rid, **fields):
    """진행 행 칸을 고친다(없으면 만든다). 칸 이름은 허용 목록(`_PROGRESS_COLS`)만 — 키워드 이름이 SQL 에 들어간다."""
    bad = set(fields) - _PROGRESS_COLS
    if bad:
        raise ValueError(f"merge_progress 에 없는 칸: {sorted(bad)}")
    now = _now()
    conn.execute("INSERT OR IGNORE INTO merge_progress(mr_id, updated) VALUES(?,?)", (rid, now))
    if fields:
        sets = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE merge_progress SET {sets}, updated=? WHERE mr_id=?", (*fields.values(), now, rid))
    conn.commit()


def merge_stage_put(conn, rid, name, *, commit=True, **fields):
    """단계 사건 한 칸을 넣거나 고친다 — 준 칸만 덮는다. 결과는 `STAGE_RESULTS` 안이어야 한다."""
    bad = set(fields) - set(_STAGE_COLS)
    if bad:
        raise ValueError(f"merge_stage 에 없는 칸: {sorted(bad)}")
    if "result" in fields and fields["result"] not in STAGE_RESULTS:
        raise ValueError(f"단계 결과 밖: {fields['result']!r}")
    conn.execute("INSERT OR IGNORE INTO merge_stage(mr_id, name) VALUES(?,?)", (rid, name))
    if fields:
        sets = ", ".join(f"{k}=?" for k in fields)
        conn.execute(f"UPDATE merge_stage SET {sets} WHERE mr_id=? AND name=?", (*fields.values(), rid, name))
    if commit:
        conn.commit()


def merge_stage_drop(conn, rid, names, *, commit=True):
    """단계 사건을 지운다(짐작으로 연 칸이 다른 이름으로 밝혀졌을 때)."""
    for n in names:
        conn.execute("DELETE FROM merge_stage WHERE mr_id=? AND name=?", (rid, n))
    if commit:
        conn.commit()


def merge_progress_map(conn, ids):
    """요청 id → 진행 행 사전(없는 요청은 빠진다)."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r["mr_id"]: dict(r) for r in conn.execute(
        f"SELECT * FROM merge_progress WHERE mr_id IN ({marks})", ids)}


def merge_stages_map(conn, ids):
    """요청 id → 단계 사건 목록(seq 순). 사건 없는 요청은 빠진다."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {}
    for r in conn.execute(f"SELECT * FROM merge_stage WHERE mr_id IN ({marks}) ORDER BY mr_id, seq, name", ids):
        out.setdefault(r["mr_id"], []).append(dict(r))
    return out


def merge_reqs_recent(conn, repo, state, limit):
    """그 저장소·상태의 최근 요청(id 큰 순) — 보통 시간·지난 단계 목록 재료."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request WHERE repo=? AND state=? ORDER BY id DESC LIMIT ?", (repo, state, limit))]


def merge_reqs_live(conn):
    """도는 것·기다리는 것(running·approved·waiting) — id 순. 워커가 집는 줄 차례는 당기기가 섞이므로(이슈 #2362)
    차례가 필요한 호출자는 `merge_lane_key` 로 다시 정렬한다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request WHERE state IN ('running','approved','waiting') ORDER BY id ASC")]


def merge_flaky_add(conn, mr_id, repo, lane, test, at=None):
    """flaky 한 건(이슈 #1322) → 새로 적었나. 같은 (요청·저장소·레인·테스트) 는 무시한다(보류 뒤 재게이트)."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO merge_flaky(mr_id, repo, lane, test, at) VALUES(?,?,?,?,?)",
        (mr_id, repo, lane, test, at or _now()))
    conn.commit()
    return cur.rowcount > 0


def merge_flaky_since(conn, since, repo=None, test=None):
    """`since`(같은 꼴의 시각 글) 이후 flaky 를 (저장소, 테스트) 로 묶는다 → 많은 순 사전 목록. 칸: repo · test ·
    lanes(쉼표) · n · last · mr_ids(최근 순) · issues(그 요청들의 서로 다른 이슈, 최근 순. 이슈 #20837) · issue_id(올렸으면).
    `repo`·`test` 를 주면 그 하나만."""
    where, args = ["f.at >= ?"], [since]
    if repo is not None:
        where.append("f.repo = ?")
        args.append(repo)
    if test is not None:
        where.append("f.test = ?")
        args.append(test)
    rows = conn.execute(
        "SELECT f.repo, f.test, f.lane, f.mr_id, f.at, i.issue_id, m.issue_id AS req_issue FROM merge_flaky f"
        " LEFT JOIN merge_flaky_issue i ON i.repo = f.repo AND i.test = f.test"
        " LEFT JOIN merge_request m ON m.id = f.mr_id"
        f" WHERE {' AND '.join(where)} ORDER BY f.at DESC, f.id DESC", args).fetchall()
    out = {}
    for r in rows:
        g = out.setdefault((r["repo"], r["test"]), {
            "repo": r["repo"], "test": r["test"], "lanes": [], "n": 0, "last": r["at"],
            "mr_ids": [], "issues": [], "issue_id": r["issue_id"]})
        g["n"] += 1
        if r["lane"] not in g["lanes"]:
            g["lanes"].append(r["lane"])
        if r["mr_id"] not in g["mr_ids"]:
            g["mr_ids"].append(r["mr_id"])
        if r["req_issue"] is not None and r["req_issue"] not in g["issues"]:
            g["issues"].append(r["req_issue"])
    for g in out.values():
        g["lanes"] = ",".join(g["lanes"])
    # 많은 순, 같으면 최근 순 — 행은 이미 최근 순으로 왔고 sorted 는 안정 정렬이다.
    return sorted(out.values(), key=lambda g: -g["n"])


def merge_flaky_issue(conn, repo, test):
    """그 flaky 테스트에 올린 이슈 번호, 없으면 None."""
    r = conn.execute("SELECT issue_id FROM merge_flaky_issue WHERE repo=? AND test=?",
                     (repo, test)).fetchone()
    return r[0] if r else None


def merge_flaky_issue_set(conn, repo, test, issue_id):
    """올린 이슈를 적는다. 같은 (저장소, 테스트)면 새 번호로 갈아 끼운다 — 표는 그 시험의 가장 새 이슈를 든다(이슈 #20837).
    앞 이슈는 새 이슈의 본문과 출처 글이 든다."""
    conn.execute(
        "INSERT INTO merge_flaky_issue(repo, test, issue_id, at) VALUES(?,?,?,?)"
        " ON CONFLICT(repo, test) DO UPDATE SET issue_id=excluded.issue_id, at=excluded.at",
        (repo, test, issue_id, _now()))
    conn.commit()


def merge_reqs_for(conn, iid):
    """그 이슈의 머지 요청 — 등록 순(요약 입력 묶음이 시간순으로 읽는다)."""
    if onelook.looking():               # 목록은 이슈마다 묻는다 — 이미 읽은 표에서 고른다
        def by_issue():
            out = {}
            for r in reversed(merge_reqs(conn)):
                out.setdefault(r["issue_id"], []).append(r)
            return out
        return [dict(r) for r in onelook.once("merge_reqs_for", by_issue).get(iid, ())]
    return [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request WHERE issue_id=? ORDER BY id", (iid,))]


def _like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def log_lines_like(conn, ids, prefixes):
    """{이슈 id: [(at, text)]} — 그 이슈들의 로그 가운데 `prefixes` 중 하나로 시작하는 줄, id 오름차순. 질의 한 번.
    끝남 뒤 단계(이슈 #2415)가 `[배포]`·`[배포 실패]`·`[배포 되돌림]`·`[인계]` 줄을 읽는다. `issue_log` 만 친다(`issue` 표는 안 본다)."""
    ids = sorted({int(i) for i in ids})
    prefixes = tuple(p for p in prefixes if p)
    if not ids or not prefixes:
        return {}
    ph = ",".join("?" * len(ids))
    likes = " OR ".join("text LIKE ? ESCAPE '\\'" for _ in prefixes)
    out = {}
    for r in conn.execute(f"SELECT issue_id, at, text FROM issue_log WHERE issue_id IN ({ph}) AND ({likes}) ORDER BY id",
                          (*ids, *(_like_escape(p) + "%" for p in prefixes))):
        out.setdefault(int(r["issue_id"]), []).append((r["at"], r["text"]))
    return out


SUB_OPEN_STATES = ("waiting", "approved", "running")
# `sub_set` 이 쓸 수 있는 칸 — 키워드 이름이 SQL 에 들어가므로 허용 목록으로만 연다(id·created 는 못 고친다).
_SUB_SETTABLE = frozenset({
    "repo", "base", "requested_by", "executor", "trigger", "head_sha", "src_origin_sha", "commits",
    "requests", "bundle", "m_sha", "regate_count", "gated_at", "held_by", "reserved", "landed_sha",
    "work_id", "state", "detail", "hold_at", "gate_work", "uncertain"})


def _sub_requests_text(requests):
    """`requests` 는 JSON 글자로 저장한다 — 목록을 받으면 직렬화하고, 이미 글자면 그대로 둔다."""
    return requests if isinstance(requests, str) else json.dumps(list(requests), separators=(",", ":"))


def sub_insert(conn, *, repo, base, requested_by, executor, trigger, head_sha, src_origin_sha,
               commits, requests, bundle, state, commit=True):
    """팀 머지 큐 제출 한 줄(팀 콘솔 P5). 열린 제출이 (실행기, 저장소)마다 하나라는 규칙은 호출부
    (`team_queue`)가 지킨다 — 여기는 넣기만 한다. 새 번호를 돌려준다. `commit=False` 면 부른 쪽이 연
    트랜잭션 안에 남긴다(검사와 넣기를 한 트랜잭션으로 묶는 `team_queue`)."""
    now = _now()
    cur = conn.execute(
        "INSERT INTO merge_submission(repo,base,requested_by,executor,trigger,head_sha,src_origin_sha,"
        "commits,requests,bundle,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (repo, base, requested_by, executor, trigger, head_sha, src_origin_sha, commits,
         _sub_requests_text(requests), bundle, state, now, now))
    if commit:
        conn.commit()
    return cur.lastrowid


def sub_get(conn, sid):
    return conn.execute("SELECT * FROM merge_submission WHERE id=?", (sid,)).fetchone()


def sub_set(conn, sid, *, commit=True, **cols):
    """칸을 고치고 `updated` 를 함께 갱신한다. 허용 밖 칸 이름은 ValueError(아무것도 안 바꾼다).
    `commit=False` 면 부른 쪽이 연 트랜잭션 안에 남긴다."""
    bad = set(cols) - _SUB_SETTABLE
    if bad:
        raise ValueError(f"merge_submission 에 못 쓰는 칸: {sorted(bad)}")
    if "requests" in cols:
        cols["requests"] = _sub_requests_text(cols["requests"])
    sets = "".join(f"{k}=?, " for k in cols)
    conn.execute(f"UPDATE merge_submission SET {sets}updated=? WHERE id=?",
                 (*cols.values(), _now(), sid))
    if commit:
        conn.commit()


def sub_open(conn, executor, repo):
    """그 (실행기, 저장소)의 열린 제출(`waiting`·`approved`·`running`) — 가장 먼저 것, 없으면 None."""
    marks = ",".join("?" * len(SUB_OPEN_STATES))
    return conn.execute(
        f"SELECT * FROM merge_submission WHERE executor=? AND repo=? AND state IN ({marks}) "
        "ORDER BY id LIMIT 1", (executor, repo, *SUB_OPEN_STATES)).fetchone()


def sub_list(conn, *, repo=None, states=None):
    """제출 목록 — 번호 순. `states` 가 빈 목록이면 빈 결과(None 이 전체)."""
    where, args = [], []
    if repo is not None:
        where.append("repo=?")
        args.append(repo)
    if states is not None:
        states = list(states)
        where.append(f"state IN ({','.join('?' * len(states))})")
        args.extend(states)
    sql = "SELECT * FROM merge_submission"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return conn.execute(sql + " ORDER BY id", args).fetchall()


def ledger_copy_add(conn, *, issue_id, repo, branch, wt_path, file_path, content, at=None):
    """원장 사본 한 행(이슈 #1024). 같은 내용이 이미 있으면 False — 재시도 스윕이 겹쳐 불러도 안 쌓인다."""
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    cur = conn.execute(
        "INSERT OR IGNORE INTO ledger_copy (issue_id, repo, branch, wt_path, file_path,"
        " content, sha256, copied_at) VALUES (?,?,?,?,?,?,?,?)",
        (issue_id, repo or "", branch or "", wt_path, file_path, content, digest, at or _now()))
    conn.commit()
    return cur.rowcount > 0


def ledger_copies(conn, issue_id):
    """그 이슈의 원장 사본 — 뜬 순서(id 순). 세션 목록(workledger)이 읽는다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM ledger_copy WHERE issue_id=? ORDER BY id", (int(issue_id),))]


def _commit_with(conn, cur, also):
    """요청의 상태를 바꾼 그 트랜잭션에 `setting` 행들(`also` — `(열쇠, 값)`)도 적고 commit 한다(이슈 #20676). 바꾼 행이 없으면 안 적는다. 하나라도
    지면 둘 다 없던 일이다 — 끝난 요청과 그 뒷일 가운데 하나만 남는 때가 없다."""
    try:
        for key, value in also if cur.rowcount > 0 else ():
            conn.execute(_SETTING_PUT, (key, value, _now()))
        conn.commit()
    except Exception:
        if also:
            conn.rollback()
        raise
    return cur.rowcount > 0


def merge_req_mark(conn, rid, state, detail="", also=()):
    """상태 전이 + 사유 기록. 허용 목록 밖 상태는 False(아무것도 안 바꾼다). `also` 는 함께 적을 `setting` 행이다(`_commit_with`)."""
    if state not in MERGE_STATES:
        return False
    cur = conn.execute(
        "UPDATE merge_request SET state=?, detail=?, updated=? WHERE id=?",
        (state, detail, _now(), rid))
    return _commit_with(conn, cur, also)


def merge_req_set_work(conn, rid, work_id):
    """그 요청을 처리하는 `merge_local` 일 번호를 적는다(팀 콘솔 P2). 상태·사유는 안 건드린다."""
    conn.execute("UPDATE merge_request SET work_id=? WHERE id=?", (work_id, rid))
    conn.commit()


def merge_req_set_bundle(conn, rid, *, pack=None, bundle=None):
    """묶기 두 칸(이슈 #20701, 뜻은 `merge_request` 표의 주석) 가운데 준 것만 적는다. 상태·사유는 안 건드린다."""
    conn.execute("UPDATE merge_request SET pack=COALESCE(?, pack), bundle=COALESCE(?, bundle) WHERE id=?", (pack, bundle, rid))
    conn.commit()


def merge_req_set_log(conn, rid, mark):
    """`gate_log` 칸을 적는다(이슈 #20676). 상태·사유는 안 건드린다."""
    conn.execute("UPDATE merge_request SET gate_log=? WHERE id=?", (mark, rid))
    conn.commit()


def merge_req_set_again(conn, rid, text):
    """`again` 칸(이슈 #20837, 뜻은 `merge_request` 표의 주석)을 적는다. 상태·사유는 안 건드린다."""
    conn.execute("UPDATE merge_request SET again=? WHERE id=?", (text, rid))
    conn.commit()


def merge_req_again(row):
    """행의 `again` 칸 → 사전. 비었거나 못 읽으면 빈 사전이다 — 이미 다시 섰는지는 이것이 아니라 칸이 비었나로 본다."""
    try:
        got = json.loads(row["again"] or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def merge_req_came(row):
    """그 요청이 줄에 온 때(epoch), 못 읽으면 None. 만든 때이고, 진 뒤 다시 섰으면 다시 선 때다 — 만든 때로 두면 다시 도는 요청이 곧바로
    또 맨 앞에 선다(이슈 #20837). 보류나 줄로 돌아간 것은 칸을 안 적고, 한 판만 돌고 적은 칸(`once`)은 다시 선 것이 아니라 온 때를 지닌다."""
    cell = merge_req_again(row)
    for at in (None if cell.get("once") else cell.get("at"), row["created"]):
        try:
            return int(_dt.datetime.fromisoformat(at).timestamp())
        except (TypeError, ValueError):
            continue
    return None


def merge_req_claim(conn, rid, detail="처리 중"):
    """approved → running 조건부 전이(compare-and-swap) — 워커 전용.

    이슈 #113 Task 10 독립 리뷰(round 1) 실측 — approved 를 취소 가능 상태로
    열면서, drain() 의 기존 read-then-write(`merge_req_next` 로 읽고 그냥
    `merge_req_mark(..., "running", ...)`)가 경합 창을 만들었다: 워커가 X 를
    approved 로 읽은 직후, 콘솔 스레드가 같은 X 를 취소해도(state→canceled)
    unconditional UPDATE 가 그걸 그냥 덮어쓰고 머지를 강행한다. 두 스레드가
    같은 파일서술자로 flock 을 공유하지 않는 한(콘솔은 워커 락을 아예 안
    잡는다 — 잡게 하면 HTTP 응답이 다분짜리 머지에 묶인다, 컨트롤러 판정)
    락으로는 못 막고, 원자적 조건부 UPDATE 로 DB 가 직접 막아야 한다.

    `WHERE id=? AND state='approved'` 가 원자적 compare-and-swap 이다 —
    SQLite 는 단일 UPDATE 문 안에서 다른 커넥션의 동시 쓰기와 이 조건 검사를
    쪼갤 수 없다(같은 DB 파일에 대한 쓰기는 직렬화된다). rowcount 가 0 이면
    읽은 시점과 이 호출 사이에 상태가 바뀐 것이다(취소됐거나 다른 워커가
    먼저 집었거나) — 호출자는 그 행을 건너뛰어야지 다시 실행하면 안 된다."""
    cur = conn.execute(
        "UPDATE merge_request SET state='running', detail=?, updated=? "
        "WHERE id=? AND state='approved'",
        (detail, _now(), rid))
    conn.commit()
    return cur.rowcount > 0


def merge_req_mark_if(conn, rid, allowed, state, detail="", clear_bump=False, also=()):
    """허용 상태일 때만 전이한다(compare-and-swap) — 사람 버튼 공용.

    `merge_req_cancel` 과 같은 이유의 범용판이다(독립 리뷰 Minor, 이슈 #165):
    승인·재시도·내리기는 `merge_queue._transition` 에서 read-then-write 로
    돌아, 읽은 뒤 워커가 그 행을 집으면(approved→running→merged) 쓰기가 그
    위를 덮어 "내렸다고 적혔는데 머지는 됐다" 가 된다. 창이 좁다는 것은 안
    일어난다는 뜻이 아니다.

    rowcount 가 0 이면 그 사이 상태가 바뀐 것이다 — 호출자는 됐다고 말하면
    안 된다.

    `clear_bump` 는 당김(이슈 #2362)을 지운다 — 재시도(failed→approved)가 쓴다. 당긴 채 실패한 요청의 옛 당김이
    남으면 재시도한 행이 줄 맨 앞에 끼어든다. 다시 줄을 섰다는 표시(`again`, 이슈 #20837)도 함께 지운다 — 사람이 새로 시작한 판이다. `also` 는 함께 적을 `setting` 행이다(`_commit_with`)."""
    if state not in MERGE_STATES:
        return False
    marks = ",".join("?" * len(allowed))
    unbump = ", bump=0, bumped_at='', bumped_by='', again=''" if clear_bump else ""
    cur = conn.execute(
        f"UPDATE merge_request SET state=?, detail=?, updated=?{unbump} "
        f"WHERE id=? AND state IN ({marks})",
        (state, detail, _now(), rid, *allowed))
    return _commit_with(conn, cur, also)


def merge_req_cancel(conn, rid, detail="사람이 취소"):
    """waiting·approved → canceled 조건부 전이(compare-and-swap) — 사람 버튼용.

    `merge_req_claim` 과 같은 이유이자 반대 방향이다. 취소는 **자동 모드에서
    사람이 가진 유일한 브레이크**인데, read-then-unconditional-write 로 두면
    읽은 뒤 워커가 그 행을 집어(approved→running) 머지를 시작한 사이에 쓰기가
    끼어들어 "취소했다고 로그에 적혔는데 머지는 됐다" 가 된다. 창이 좁다는
    것은 안 일어난다는 뜻이 아니다 — 브레이크는 좁은 창에서도 들어야 한다.

    rowcount 가 0 이면 그 사이 상태가 바뀐 것이다(워커가 집었거나 이미
    끝났다) — 호출자는 **취소됐다고 말하면 안 된다**."""
    marks = ",".join("?" * len(MERGE_CANCELABLE_STATES))
    cur = conn.execute(
        f"UPDATE merge_request SET state='canceled', detail=?, updated=? "
        f"WHERE id=? AND state IN ({marks})",
        (detail, _now(), rid, *MERGE_CANCELABLE_STATES))
    conn.commit()
    return cur.rowcount > 0


def setting_get(conn, key, default=""):
    """키/값 조회 — 없으면 `default`. 이 함수의 기본은 항상 `""` 다.

    `cal.overlay_personal`(개인 캘린더 겹쳐보기)처럼 **논리 기본값이 켬**인
    설정은 이 함수가 아니라 호출자(`calsync.overlay_on`)가 판정한다 — '값이
    없다' 와 '껐다' 를 여기서 같은 `""` 로 뭉치면, 토글을 한 번도 안 만진
    사람과 명시적으로 끈 사람을 구분할 길이 없어진다. 그래서 그 설정만은
    "명시값 '0' 이어야 꺼짐" 을 호출자 쪽에서 가른다."""
    r = conn.execute("SELECT value FROM setting WHERE key=?",
                     (key,)).fetchone()
    return r["value"] if r else default


_SETTING_PUT = ("INSERT INTO setting(key,value,updated) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated")


def setting_set(conn, key, value):
    conn.execute(_SETTING_PUT, (key, str(value), _now()))
    conn.commit()


def setting_swap(conn, key, old, new):
    """값이 `old` 인 때만 `new` 로 바꾼다 → 내가 바꿨나. 둘이 함께 불러도 하나만 참이다."""
    n = conn.execute("UPDATE setting SET value=?, updated=? WHERE key=? AND value=?", (str(new), _now(), key, str(old))).rowcount
    conn.commit()
    return n == 1


def deploy_say(conn, unit, at, sha=""):
    """배포가 돈다고 적거나 맥박을 올린다. 배포는 파일 잠금 하나로 막혀 한 번에 하나라 앞의 행은 죽은 것이다."""
    conn.execute("INSERT INTO deploy_state(id, unit, at, beat, sha) VALUES (1, ?, ?, CAST(strftime('%s','now') AS INTEGER), ?) "
                 "ON CONFLICT(id) DO UPDATE SET unit=excluded.unit, at=excluded.at, beat=excluded.beat, sha=excluded.sha", (unit, int(at), sha))
    conn.commit()


def deploy_hush(conn, unit, at):
    """제가 적은 알림을 지운다."""
    conn.execute("DELETE FROM deploy_state WHERE unit=? AND at=?", (unit, int(at)))
    conn.commit()


def deploy_said(conn):
    """지금 적힌 배포 → `{"unit", "at", "sha", "age": 맥박이 묵은 초}` 나 None. 나이는 DB 를 든 PC 의 시계로만 잰다 — 두 PC 의 시계가 어긋나도 같다."""
    r = conn.execute("SELECT unit, at, sha, CAST(strftime('%s','now') AS INTEGER) - beat AS age FROM deploy_state WHERE id=1").fetchone()
    return dict(r) if r else None


def _merge_repo_where(repo):
    """저장소 줄 조건(이슈 #1538) — `repo` 가 None 이면 조건 없음(옛 뜻: 저장소를 가리지 않는다).

    빈 `repo` 컬럼은 기본 저장소다(`merge_worker._repo_key` 와 같은 눕힘 — 컬럼이 `DEFAULT 'edge'` 로 붙기 전 행은
    전부 EdgeSquare 였다). 그래서 비교는 컬럼 값이 아니라 눕힌 값으로 한다."""
    if repo is None:
        return "", ()
    return " AND COALESCE(NULLIF(repo,''), ?) = ?", (config.MERGE_REPO_DEFAULT, repo)


def merge_lane_key(row):
    """줄 안 차례의 열쇠(이슈 #2362) — `(-bump, id)`. 작을수록 먼저 돈다.

    SQL(`merge_req_next` 의 `ORDER BY bump DESC, id ASC`)과 파이썬 정렬(워커 `_next_after`·화면 `wait_reason`·
    `_sum_idle`·`merge_progress._queue_estimate`)이 이 하나를 같이 쓴다 — 갈리면 화면이 말하는 차례와 워커가 집는
    차례가 어긋난다. `bump` 칸이 없거나 비면(옛 꼴 dict) 0 이라 FIFO 그대로다."""
    return (-(row.get("bump") or 0), row["id"])


# approved 행에 박히는 **평이한** detail — 등록·승인·재시도·회수가 쓰는 글이다. 이 밖의 detail 은 워커가 보류하며
# 남긴 사유(`보류(k/3): …`, 스테이지 보류)라 사람이 정리해야 풀린다. 판정의 정본은 여기고 `merge_queue.is_held` 가
# 이 함수를 부른다(이슈 #2362 — 당기기가 「앞」을 셀 때 화면과 같은 판정을 써야 해서 tracker 로 내렸다).
MERGE_PLAIN_APPROVED = frozenset(("자동 처리 대기", "사람이 승인", "사람이 재시도",
                                  "워커가 멈춰 회수했다 — 다시 집는다"))


def merge_req_held(row):
    """approved 행이 워커 보류 사유를 달고 있나 — 평이한 detail 밖이면 보류다."""
    return bool(row.get("detail")) and row["detail"] not in MERGE_PLAIN_APPROVED


def merge_req_next(conn, repo=None):
    """워커가 집을 다음 한 건 — approved 중 줄 차례가 첫째인 것(`bump DESC, id ASC`, `merge_lane_key`).

    당긴 행이 없으면 가장 낮은 id(FIFO)다. **줄은 저장소마다다**(이슈 #1538) — `repo` 를 주면 그 저장소 행만
    본다. 저장소마다 워커·락이 따로라 한 저장소 안에서만 차례다. `repo` 없이 부르는 것은 「무엇이든 기다리나」를
    묻는 자리뿐이다."""
    where, args = _merge_repo_where(repo)
    r = conn.execute(
        f"SELECT * FROM merge_request WHERE state='approved'{where} "
        "ORDER BY bump DESC, id ASC LIMIT 1", args).fetchone()
    return dict(r) if r else None


def _merge_lane_ahead(conn, row):
    """`row` 의 저장소 줄에서 그보다 먼저 돌 approved 행들(줄 차례 순) — **보류 행도 든다**.

    워커는 보류 행을 패스를 넘어 건너뛰지 않는다: `merge_req_next` 에 보류 거르기가 없고 `drain` 의 `held` 는 한
    패스 동안만 산다. 보류 행은 틱마다 다시 집혀 게이트를 다시 돈다 — 줄 차례에서 정말 앞이다."""
    lane = row.get("repo") or config.MERGE_REPO_DEFAULT
    where, args = _merge_repo_where(lane)
    me = merge_lane_key(row)
    rows = [dict(r) for r in conn.execute(
        f"SELECT * FROM merge_request WHERE state='approved' AND id<>?{where}", (row["id"], *args))]
    return sorted((r for r in rows if merge_lane_key(r) < me), key=merge_lane_key)


def merge_req_bump(conn, rid, by):
    """approved 요청 하나를 그 저장소 줄의 다음 차례로 당긴다(이슈 #2362) — 조건부 UPDATE(compare-and-swap).

    돌려주는 것: `{"ok", "already", "state", "passed"}`. `ok` 는 지금 그 요청이 줄 맨 앞인가(당겼거나 이미였다),
    `already` 는 손대지 않았다(이미 그 줄 approved 가운데 첫째), `state` 는 지금 상태(없는 요청은 None),
    `passed` 는 이 요청이 지나간 행들(줄 차례 순, 당기기 전 앞에 있던 approved — 보류 행도 든다, `_merge_lane_ahead`).

    approved 밖은 거절이다 — waiting 은 워커가 집지 않으니 승인한 뒤 당긴다. 읽은 뒤 워커가 집으면(running) UPDATE
    가 0 행이라 `ok=False` 다(`merge_req_cancel` 과 같은 계약 — 호출자는 당겼다고 말하지 않는다).

    `bump` = 그 줄 approved 최댓값 + 1 — 나중에 당긴 것이 먼저 당긴 것보다 앞선다(보류 행의 값도 센다: 보류가
    풀리면 그 값대로 줄에 돌아온다). `updated` 는 안 건드린다 — 낡은 running 회수·팀 재투입이 그 칸을 본다.
    이슈 로그는 여기서 안 쓴다(화면 층 몫)."""
    row = merge_req(conn, rid)
    if row is None:
        return {"ok": False, "already": False, "state": None, "passed": []}
    if row["state"] != "approved":
        return {"ok": False, "already": False, "state": row["state"], "passed": []}
    ahead = _merge_lane_ahead(conn, row)
    if not ahead:
        return {"ok": True, "already": True, "state": "approved", "passed": []}
    where, args = _merge_repo_where(row.get("repo") or config.MERGE_REPO_DEFAULT)
    cur = conn.execute(
        "UPDATE merge_request SET bump=(SELECT COALESCE(MAX(bump), 0) + 1 FROM merge_request "
        f"WHERE state='approved'{where}), bumped_at=?, bumped_by=? WHERE id=? AND state='approved'",
        (*args, _now(), str(by or ""), rid))
    conn.commit()
    if cur.rowcount == 0:
        now = merge_req(conn, rid)
        return {"ok": False, "already": False, "state": now["state"] if now else None, "passed": []}
    return {"ok": True, "already": False, "state": "approved", "passed": ahead}


def merge_req_lanes(conn, minutes=30):
    """워커가 돌 일이 있는 저장소 키 목록(눕힌 키, 이름순) — `--tick` 이 저장소마다 워커를 띄우는 재료(이슈 #1538).

    일은 셋이다: approved 행 · `merge_local` 일이 붙은 running 행(죽은 워커의 일을 재야 한다) · `work_id` 없는
    낡은 running 행(옛 회수, `merge_req_stale_running`). 셋째를 빼면 회수가 저장소 락 안(`drain`)으로 옮겨 간
    뒤 다른 일이 없는 저장소의 낡은 행을 아무도 안 거둔다."""
    import datetime as _dtm
    cutoff = (_dtm.datetime.now()
              - _dtm.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")
    rows = conn.execute(
        "SELECT DISTINCT COALESCE(NULLIF(repo,''), ?) FROM merge_request WHERE state='approved' "
        "OR (state='running' AND (work_id IS NOT NULL OR updated<?))",
        (config.MERGE_REPO_DEFAULT, cutoff)).fetchall()
    return sorted(r[0] for r in rows)


def merge_req_stale_running(conn, minutes=30, repo=None):
    """죽은 워커가 남긴 running — updated 가 기준보다 오래된 것만.

    **`work_id` 가 없는 행만이다**(팀 콘솔 P2) — `merge_local` 일이 붙은 행은 다음 워커가 다시
    머지하지 않고 잰다(`merge_worker.settle_uncertain`). 이 거르기는 재기와 한 커밋에 있다 — 따로
    되돌리면 `work_id` 가 붙은 `running` 행을 아무도 거두지 않는다. 남는 것은 옛 행(배포 순간 도는 머지)뿐.

    _now() 가 'T' 구분자(%Y-%m-%dT%H:%M:%S)를 쓰므로 문자열 비교 기준도
    같은 형식이어야 대소가 성립한다 — 공백 구분자면 'T' < ' '(아스키 0x54
    vs 0x20)라 같은 날짜에서도 비교가 뒤집힌다.

    `repo` 를 주면 그 저장소 줄만이다(이슈 #1538) — 회수는 그 저장소 락을 쥔 워커가 하므로, 다른 저장소의
    도는 게이트(30분을 넘기는 edge 게이트)를 「죽은 워커의 것」으로 거두면 안 된다."""
    import datetime as _dtm
    cutoff = (_dtm.datetime.now()
              - _dtm.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S")
    where, args = _merge_repo_where(repo)
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM merge_request WHERE state='running' AND work_id IS NULL AND updated<?{where} "
        "ORDER BY id ASC", (cutoff, *args))]


def merge_req_lost_running(conn, repo):
    """붙은 `merge_local` 일이 이미 끝났는데 `running` 인 그 저장소 행. 도는 요청의 일은 열려 있으므로, 그 저장소 락을 쥔 자리에서 보면
    죽은 워커가 집고서 새 일을 적기 전에 멈춘 것이다. `merge_req_stale_running` 은 `work_id` 가 있어 안 거둔다."""
    where, args = _merge_repo_where(repo)
    return [dict(r) for r in conn.execute(
        "SELECT * FROM merge_request WHERE state='running' AND work_id IN "
        f"(SELECT id FROM work WHERE state IN ('done', 'failed', 'refused', 'cancelled')){where} ORDER BY id", args)]


def merge_req_running_with_work(conn, repo=None):
    """`merge_local` 일이 붙은 `running` 행이 있나 — 대기 요청이 없어도 워커가 그것을 재야 한다.
    `repo` 를 주면 그 저장소 줄만(이슈 #1538)."""
    where, args = _merge_repo_where(repo)
    return conn.execute(
        f"SELECT 1 FROM merge_request WHERE state='running' AND work_id IS NOT NULL{where} "
        "LIMIT 1", args).fetchone() is not None


# ------------------------------------------------------- 커밋 기록(이슈 #139)

# git sha 는 16진수다. 짧은 sha(7)부터 전체(40, sha256 저장소는 64)까지 받되
# **형식 밖은 거절한다** — 이 표는 "무엇이 이 이슈로 들어갔나"의 사본이라,
# sha 가 아닌 글자가 섞이면 나중에 git 으로 되짚을 수 없는 행이 남는다.
_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
# GitHub 슬러그(`org/repo`) 형식 — **저장 게이트가 여기 한 곳**이라는 계약을
# 이 컬럼도 지키게 한다. `commits.gh_slug` 는 원격 URL 을 이 꼴로 *접는*
# 정규화기이고, 형식 판정의 정본은 이 상수다(commits 가 이걸 import 해 쓴다).
# 두 구획 모두 alnum 으로 시작하게 강제하는 것이 요점이다 — `..` 가 통째
# 구획이 될 수 없어 경로를 거스르는 조각이 애초에 못 들어온다.
GH_SLUG_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")

# `commit_add` 반환 — 빈 `gh_repo` 를 채웠다(새 행이 생긴 게 아니다).
FILLED = "filled"
# 한 번에 박을 수 있는 커밋 수. 실수로 `git log`(전체 이력)를 통째로 보낸
# 경우를 잘라 낸다 — 브랜치 하나의 커밋은 실측 1~30건대다.
COMMIT_MAX = 200


def commit_add(conn, issue_id, sha, subject="", at="", branch="", source="",
               gh_repo=""):
    """커밋 한 건을 이슈에 박는다 → 새 id, 이미 있으면(멱등) None.

    형식 밖 sha·없는 이슈도 None 이다 — **정본(git)으로 되짚을 수 없는 행을
    만들지 않는다**. 되돌리는 길(수정·삭제)은 두지 않는다(append-only).
    sha 는 소문자로 접는다: `git log` 는 소문자를 내지만 사람이 CLI 에
    대문자로 붙여 넣으면 같은 커밋이 두 줄이 된다(유니크는 글자 비교다).

    **`gh_repo` 만은 이미 있는 행에도 채운다**(이슈 #139 후속). append-only
    의 뜻은 "일어난 일을 고쳐 쓰지 않는다" 지 "빈 칸을 영영 못 채운다" 가
    아니다 — 이 컬럼이 생기기 전에 박힌 행은 슬러그가 비어 링크가 안 걸리고,
    같은 커밋을 다시 등록해도 유니크에 걸려 영영 못 고친다. 그래서 **빈
    값일 때만** 채운다: 이미 값이 있으면 건드리지 않고, sha·제목·시각은
    어떤 경우에도 안 건드린다. 채움이 일어나도 반환은 None 이다(새 행이
    생긴 게 아니다)."""
    sha = (sha or "").strip().lower()
    if not _SHA_RE.match(sha):
        return None
    try:
        iid = int(issue_id)
    except (TypeError, ValueError):
        return None
    if conn.execute("SELECT 1 FROM issue WHERE id=?",
                    (iid,)).fetchone() is None:
        return None
    gh_repo = (gh_repo or "").strip()
    if gh_repo and not GH_SLUG_RE.match(gh_repo):
        # 형식 밖 슬러그는 담지 않는다 — 렌더가 fail-closed 라 링크로 새지는
        # 않지만, 저장 게이트가 한 곳이라는 계약이 이 컬럼만 예외가 되면
        # 다음 사람이 "여기 값은 검사된 것" 이라는 전제를 못 세운다.
        gh_repo = ""
    cur = conn.execute(
        "INSERT OR IGNORE INTO issue_commit(issue_id,sha,subject,at,branch,"
        "source,gh_repo,recorded) VALUES(?,?,?,?,?,?,?,?)",
        (iid, sha, (subject or "").strip(), (at or "").strip(),
         (branch or "").strip(), (source or "").strip(), gh_repo, _now()))
    filled = False
    if not cur.rowcount and gh_repo:
        # 구멍 메우기 — 빈 칸일 때만(위 docstring). **`sha` 조건이 없으면 안
        # 된다**: 한 이슈에 두 저장소의 커밋이 섞이는 것이 이 조합의 기본이라
        # (EdgeSquare 커밋은 머지 워커가, claude-home 커밋은 CLI 가 박는다),
        # sha 를 빼면 CLI 한 번에 그 이슈의 빈 칸 **전부**가 남의 저장소로
        # 물들어 카드가 엉뚱한 커밋 페이지로 보낸다.
        up = conn.execute("UPDATE issue_commit SET gh_repo=?"
                          " WHERE issue_id=? AND sha=? AND gh_repo=''",
                          (gh_repo, iid, sha))
        filled = bool(up.rowcount)
    conn.commit()
    # rowcount 0 == OR IGNORE 가 유니크에서 접었다(이미 있는 커밋).
    if cur.rowcount:
        return cur.lastrowid
    return FILLED if filled else None


def commit_add_many(conn, issue_id, entries, branch="", source="",
                    gh_repo=""):
    """여러 건 → (새로 박은 수, 건너뛴 수, 링크 보강한 수).

    **보강을 따로 세는 이유**(2026-08-21 독립 리뷰 I3): 안 세면 성공한 보강과
    아무 일도 안 한 재등록이 사용자에게 **바이트까지 같은 문장**으로 나간다 —
    `bin/issue-commit` 이 "링크가 안 걸린 커밋이 보이면 한 번 더 돌려라" 고
    안내하는데, 시키는 대로 해도 됐는지 알 길이 없고 origin 이 GitHub 이
    아니라 영영 안 될 때도 같은 문장이다. 이 모듈이 반대 방향으로는 이미
    같은 판단을 한다("조용한 절단은 '전부 박았다'로 읽힌다").

    건너뜀은 중복이거나 형식 밖이다.

    **부분 성공이 정상이다** — 한 건이 형식 밖이라고 나머지를 버리면, 같은
    범위를 다시 보내도 계속 아무것도 안 들어간다. 상한(COMMIT_MAX) 밖은
    자르지 않고 **거절**한다(None) — 조용한 절단은 '전부 박았다'로 읽힌다."""
    entries = list(entries or [])
    if len(entries) > COMMIT_MAX:
        return None
    added = skipped = filled = 0
    for e in entries:
        rid = commit_add(conn, issue_id, e.get("sha", ""),
                         subject=e.get("subject", ""), at=e.get("at", ""),
                         branch=branch, source=source, gh_repo=gh_repo)
        if rid is None:
            skipped += 1
        elif rid is FILLED:
            # 새 행은 아니다 — 있던 행의 빈 칸을 채웠다. 건너뜀으로 세면
            # 사용자에게 "아무 일도 없었다" 로 보고하게 된다.
            filled += 1
            skipped += 1
        else:
            added += 1
    return added, skipped, filled


def commits_for(conn, issue_id):
    """그 이슈의 커밋 — 최신이 위(리포트·로그 카드와 같은 순서).

    정렬 키가 `at`(커밋 시각) 인 이유는 등록 순서가 시간 순서가 아니기
    때문이다: 머지 워커가 브랜치 전체를 한 번에 박고 나서 CLI 가 더 오래된
    커밋 한 건을 뒤늦게 박을 수 있다. `at` 이 빈 행(시각을 못 읽은 입력)은
    `at DESC` 만으로 이미 맨 뒤로 간다 — SQLite 에서 `''` 는 어떤 비어 있지
    않은 문자열보다 작다. 앞에 `(at='') ASC` 를 덧대 봐야 아무 일도 안
    한다(독립 리뷰 Minor: 그 항을 지워도 그물이 전부 초록이었다).

    **동시각 동률은 id 오름차순이다**(실측: 임시 저장소의 연속 커밋 2건은
    같은 초에 찍혀 `at` 이 글자까지 같다 — 드문 경우가 아니라 스크립트가
    만드는 커밋의 기본값이다). 한 배치는 `git log` 출력 순서(최신이 위)
    그대로 들어가므로, 같은 초 안에서는 **먼저 들어간 행이 더 최신**이다 —
    여기서 id 를 내림차순으로 두면 그 한 배치의 순서만 거꾸로 뒤집힌다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_commit WHERE issue_id=?"
        " ORDER BY at DESC, id ASC", (issue_id,))]


# ------------------------------------------------------- 세션 이벤트(스펙 2026-08-17 C·D)

def _event(conn, kind, issue_id=None, bg_id="", detail=""):
    """커밋 없이 기록만 — 호출자 트랜잭션에 편승한다(add_session 등).
    단독 기록은 add_event 를 써라."""
    conn.execute(
        "INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
        " VALUES(?,?,?,?,?)", (_now(), kind, issue_id, bg_id, detail))


def add_event(conn, kind, issue_id=None, bg_id="", detail="", *, commit=True):
    """단독 이벤트 기록(콘솔 cleanup 등 — 다른 쓰기와 트랜잭션을 안 묶는 자리).
    `commit=False` 면 부르는 쪽 트랜잭션에 든다(`add_log`·`add_issue_tag` 와 같은 꼴)."""
    _event(conn, kind, issue_id, bg_id, detail)
    if commit:
        conn.commit()


def _not_chat(col):
    """그 칸의 번호가 일반 대화(이슈 #20544)가 아니라는 SQL 조건 — 「최근 처리」와 사람 할 일은 이슈의 일만 센다. 이슈가 된 대화와 지운
    이슈는 든다."""
    return f"NOT EXISTS (SELECT 1 FROM issue_live x WHERE x.id={col} AND x.kind='{CHAT_KIND}')"


def events(conn, limit=20, kinds=None, since=None):
    """세션 이벤트 최신순. kinds=('close','report') 같은 tuple 필터,
    since='2026-08-17T00:00:00' 이상만. 이슈 삭제 후에도 행은 남는다(스펙 C). 일반 대화의 사건은 뺀다."""
    sql, vals = "SELECT * FROM session_event", []
    conds = [_not_chat("session_event.issue_id")]
    if kinds:
        conds.append(f"kind IN ({','.join('?' * len(kinds))})")
        vals.extend(kinds)
    if since:
        conds.append("at >= ?")
        vals.append(since)
    sql += " WHERE " + " AND ".join(conds) + " ORDER BY id DESC LIMIT ?"
    vals.append(limit)
    return [dict(r) for r in conn.execute(sql, vals)]


def closed_daily(conn, days=7, now=None):
    """[(날짜, 건수)] — **처리된 것**의 날짜별 수, 오래된 것부터 `days` 칸.
    건이 없는 날도 0 으로 선다(칸이 빠지면 막대가 날짜를 건너뛴다).

    **무엇을 '처리' 로 세는가는 `/recent` 가 정한 것을 그대로 쓴다**(recent.py
    머리말): 이슈가 닫혔거나(`close`), 세션이 결과 리포트를 냈거나(`report`),
    머지가 착지했으면(`merge_request.state='merged'`) 한 건이다. 시작
    (`launch`)·정리(`cleanup`)·되돌림(`reopen`)·실패한 머지는 안 센다.
    정의가 갈리면 같은 화면 한 장에서 막대와 「최근 처리」가 서로 다른
    '처리' 를 말한다.

    **이슈로 접지 않는다** — `recent._rows` 가 이벤트 한 줄을 한 행으로 세므로
    여기도 행 단위다(관제 카드의 `done_n` 은 이슈로 접는데, 그건 *수 하나*라
    사람이 대조할 방법이 없어 부풀림을 막아야 하는 자리였다).

    창은 **달력일**이다: `days` 칸짜리 막대의 첫 칸이 곧 시작일이라, 굴러가는
    `days×24시간` 으로 자르면 첫 칸만 반나절짜리가 된다. `at` 은
    `%Y-%m-%dT%H:%M:%S` 라 날짜 문자열과 그대로 비교된다."""
    today = (_dt.date.fromisoformat((now or _now())[:10]) if now is not None
             else _dt.date.today())
    span = [today - _dt.timedelta(days=n) for n in range(max(int(days), 1))][::-1]
    since = span[0].isoformat()
    counts = {d.isoformat(): 0 for d in span}
    rows = conn.execute(
        "SELECT d, COUNT(*) AS n FROM ("
        "  SELECT substr(at,1,10) AS d FROM session_event"
        f"   WHERE kind IN ('close','report') AND at >= ? AND {_not_chat('session_event.issue_id')}"
        "  UNION ALL"
        "  SELECT substr(updated,1,10) AS d FROM merge_request"
        "   WHERE state='merged' AND updated >= ?"
        ") GROUP BY d", (since, since))
    for r in rows:
        if r["d"] in counts:
            counts[r["d"]] = int(r["n"])
    return [(d.isoformat(), counts[d.isoformat()]) for d in span]


def notify_sessions(conn, bg_ids):
    """notify=1 세션만 [{bg_id, issue_id, title}] — watch 의 blocked 알림 대상. 일반 대화의 세션도 든다(`issue_live`)."""
    ids = [b for b in bg_ids if b]
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return [dict(r) for r in conn.execute(
        "SELECT s.bg_id, s.issue_id, i.title FROM issue_session s"
        " JOIN issue_live i ON i.id=s.issue_id"
        f" WHERE s.notify=1 AND s.bg_id IN ({marks})", ids)]


def recently_closed(conn, issue_id, since_iso):
    """그 이슈가 done 이고 done_at 이 since 이후인가 — 완주 알림과 겹침 판정."""
    r = conn.execute(
        "SELECT 1 FROM issue WHERE id=? AND state='done' AND done_at>=? LIMIT 1",
        (issue_id, since_iso)).fetchone()
    return r is not None


def chain_has_notify(conn, iid):
    """트랙 구성원 어느 이슈든 notify=1 발사가 있으면 True(완주 알림 게이트).

    완주를 재는 집합(`open_track_members`)과 같은 트랙을 본다(이슈 #1799) — 사슬 전체를 보면 판 밖 후속 트랙에서 알림을
    켠 발사가 부모 트랙의 완주를 울리고, 그 반대도 같다. 판 밖 후속이 없는 사슬에서는 사슬 전체와 같다."""
    ids = [r["id"] for r in track_of(conn, iid)] or [iid]
    marks = ",".join("?" * len(ids))
    r = conn.execute(
        f"SELECT 1 FROM issue_session WHERE notify=1 AND issue_id IN ({marks})"
        " LIMIT 1", ids).fetchone()
    return r is not None


def _descendant_ids(conn, iid):
    """iid 아래 자손 id 집합(자신 제외). 순환·수동 조작은 seen 으로 끊는다 —
    chain_of 의 걷기와 같은 방어."""
    kids = {}
    for r in conn.execute(
            "SELECT id, parent_id FROM issue_task WHERE parent_id IS NOT NULL"):
        kids.setdefault(r["parent_id"], []).append(r["id"])
    out, todo = set(), [iid]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in out:
                out.add(c)
                todo.append(c)
    return out


def set_parent(conn, iid, parent_id):
    """부모 지정·해제(이슈 #55). 성공은 None, 거절은 사유 문자열 — 호출자
    (issues.handle_parent)가 화면에 그대로 싣는다(True/문자열 혼용은 truthy
    오판을 부른다).

    순환은 여기서 끊는다: 새 부모가 iid 의 자손이면 사슬이 고리가 되어
    collapse 가 seen 가드로 임의 지점에서 끊긴 반쪽을 본다. 걷기는
    안 죽지만(_descendant_ids·chain_of 의 seen) 화면 의미가 깨지므로 지정
    시점에 거절한다."""
    if get(conn, iid) is None:
        return "없는 이슈다"
    if parent_id is None:
        conn.execute("UPDATE issue SET parent_id=NULL, updated=? WHERE id=?",
                     (_now(), iid))
        conn.commit()
        return None
    if parent_id == iid:
        return "자기 자신은 부모가 될 수 없다"
    if get(conn, parent_id) is None:
        return f"없는 이슈다: #{parent_id}"
    if parent_id in _descendant_ids(conn, iid):
        return f"#{parent_id} 는 이 이슈의 후속(자손)이다 — 순환이 된다"
    conn.execute("UPDATE issue SET parent_id=?, updated=? WHERE id=?",
                 (parent_id, _now(), iid))
    # 요건 승계(이슈 #1556) — 빈 req_id 만 채운다. 이미 찬 값(사람이 정했거나 앞 부모에게서 받은 것)은 그대로 둔다.
    # 요건 행 자신은 어느 요건에도 안 달린다.
    conn.execute("UPDATE issue SET req_id=? WHERE id=? AND req_id IS NULL AND is_req=0",
                 (_inherited_req_id(conn, parent_id), iid))
    conn.commit()
    return None


def parent_candidates(conn, iid):
    """부모 select 에 실을 후보 행들 — 미완(state != done) 이슈에서 자신·자손을
    뺀 목록(최신 먼저). 현재 부모가 done 이라 목록 밖이면 맨 앞에 끼운다 —
    안 그러면 select 초기값이 표시 불가라 저장 한 번에 부모가 조용히 풀린다."""
    row = get(conn, iid)
    if row is None:
        return []
    skip = _descendant_ids(conn, iid) | {iid}
    out = [r for r in conn.execute(
        "SELECT id, title, state, parent_id FROM issue_task "
        "WHERE state != 'done' ORDER BY id DESC") if r["id"] not in skip]
    cur = row["parent_id"]
    if cur is not None and cur not in {r["id"] for r in out}:
        cur_row = get(conn, cur)
        if cur_row is not None:
            out.insert(0, cur_row)
    return out


def _dep_ancestors(conn, iid):
    """issue_dep 그래프에서 iid 로 (간접) 닿는 노드 집합(자신 제외) — iid 를
    선행으로 기다리는 이슈들. add_dep 순환 거절과 dep_candidates 제외가 같이
    쓴다. _descendant_ids 와 같은 전체 로드 + seen 걷기(수동 조작 방어)."""
    radj = {}
    for r in conn.execute("SELECT issue_id, dep_id FROM issue_dep"):
        radj.setdefault(r["dep_id"], []).append(r["issue_id"])
    out, todo = set(), [iid]
    while todo:
        for n in radj.get(todo.pop(), []):
            if n not in out:
                out.add(n)
                todo.append(n)
    return out


def dep_reject_reason(conn, iid, dep_id, *, allow_done=False):
    """선행 지정의 거절 사유(없으면 None). 아무것도 안 바꾼다.

    `add_dep` 과 관리인 정책 검사(이슈 #914 spec 5.2 dep)가 같은 판정을 쓴다 — 두 벌로
    적으면 관리인이 통과시킨 선행을 `add_dep` 이 거절하는 어긋남이 생긴다.

    `allow_done` 은 머지 대기(`merge-request --wait`, 이슈 #1539)만 쓴다 — 세션은 등록 직후 이슈를 닫으므로 기다릴
    머지 요청의 이슈는 대개 이미 `done` 이다. 그 선행은 「일이 끝났나」가 아니라 「그 머지가 착지했나」를 잇는
    줄이라 무의미하지 않다(머지 재개 `batch.merge_waiters` 는 선행의 상태를 안 본다)."""
    if get(conn, iid) is None:
        return "없는 이슈다"
    if dep_id == iid:
        return "자기 자신은 선행이 될 수 없다"
    dep = get(conn, dep_id)
    if dep is None:
        return f"없는 이슈다: #{dep_id}"
    if dep["state"] == "done" and not allow_done:
        return f"#{dep_id} 는 이미 완료다 — 선행이 무의미하다"
    if dep_id in _dep_ancestors(conn, iid):
        return f"#{dep_id} 가 이 이슈를 기다린다 — 순환이 된다"
    return None


def add_dep(conn, iid, dep_id, *, allow_done=False):
    """선행 지정(이슈 #192). 성공 None, 거절은 사유 문자열 — set_parent 계약
    (호출자가 화면에 그대로 싣는다). done 이슈를 선행으로 다는 것은 무의미라
    거절하되, 이미 걸린 선행이 나중에 done 되는 것은 정상(완료 표시로 남는다).
    `allow_done` 은 `dep_reject_reason` 참조(머지 대기만 쓴다)."""
    reason = dep_reject_reason(conn, iid, dep_id, allow_done=allow_done)
    if reason is not None:
        return reason
    conn.execute("INSERT OR IGNORE INTO issue_dep(issue_id, dep_id, created) "
                 "VALUES (?,?,?)", (iid, dep_id, _now()))
    conn.commit()
    return None


def add_deps(conn, iids, dep_id, *, commit=True):
    """여러 이슈가 같은 선행 하나를 기다리게 한다 — 전부 아니면 아무것도. 성공 None, 거절은 `"#<iid>: <사유>"`.

    `add_dep` 은 줄마다 커밋해 N줄 도중 실패가 부분 선행을 남긴다 — 맡길 거리 묶음(#1228 결정 49)이 한
    트랜잭션을 요구한다. 거절 판정은 `dep_reject_reason` 하나(관리인 정책 검사·`add_dep` 과 같은 판정)를 먼저 모두
    재고, 하나라도 걸리면 아무것도 쓰지 않는다. `commit=False` 는 호출자의 트랜잭션에 묶는다."""
    iids = [int(i) for i in iids]
    for iid in iids:
        reason = dep_reject_reason(conn, iid, dep_id)
        if reason is not None:
            return f"#{iid}: {reason}"
    now = _now()
    conn.executemany("INSERT OR IGNORE INTO issue_dep(issue_id, dep_id, created) VALUES (?,?,?)",
                     [(iid, dep_id, now) for iid in iids])
    if commit:
        conn.commit()
    return None


def remove_dep(conn, iid, dep_id, *, commit=True):
    """선행 해제 — 없는 행 삭제도 성공(멱등). `commit=False` 는 호출자의 트랜잭션에 묶는다
    (관리인 승인의 쓰기 묶음, `steward._do_launch`)."""
    conn.execute("DELETE FROM issue_dep WHERE issue_id=? AND dep_id=?",
                 (iid, dep_id))
    if commit:
        conn.commit()
    return None


def confirm_dep(conn, iid, dep_id):
    """제안된 선행(`proposed=1`)을 확정한다(이슈 #20619, 이슈 상세의 「확정」) — 그때부터 미완 선행으로 센다. 그런 제안이 없으면 False:
    그새 지워졌거나 이미 확정됐다."""
    cur = conn.execute("UPDATE issue_dep SET proposed=0 WHERE issue_id=? AND dep_id=? AND proposed=1", (iid, dep_id))
    conn.commit()
    return cur.rowcount > 0


def deps_of(conn, iid):
    """선행 전부 — 상세 카드·프롬프트용. `proposed` 가 1 이면 아직 확정 안 된 제안이다. 본문과 `resv_at` 은 예약 낱말(`reserve.state_word`)의 재료다. 보관분도 그대로 실린다
    (이슈 #712) — 의존은 사실이라 보관 여부로 달라지지 않는다. 조각이 선행으로 걸려
    있으면 `issue_task` 뷰가 자동으로 걸러 조각 제목이 카드·발사
    프롬프트에 안 실린다(코드리뷰 공급 스윕)."""
    return list(conn.execute(
        "SELECT i.id, i.title, i.state, i.body, i.resv_at, d.proposed FROM issue_dep d "
        "JOIN issue_task i ON i.id = d.dep_id WHERE d.issue_id=? ORDER BY i.id",
        (iid,)))


def dependents_of(conn, iid):
    """이 이슈를 선행으로 기다리는 이슈(후행) — `deps_of` 의 반대 방향이다.
    보관분도 그대로 실린다(이슈 #712, `deps_of` 와 같은 이유).
    조각은 `issue_task` 뷰가 거른다(deps_of 와 같은 이유)."""
    return list(conn.execute(
        "SELECT i.id, i.title, i.state, i.body, i.resv_at FROM issue_dep d "
        "JOIN issue_task i ON i.id = d.issue_id WHERE d.dep_id=? ORDER BY i.id",
        (iid,)))


def open_blockers_map(conn, ids):
    """{issue_id: [미완 선행 id…]} 일괄 조회 — 목록 렌더가 행 수와 무관하게
    쿼리 1회여야 한다(행별 N+1 금지). 조각이 선행이면 `issue_task` 뷰가
    걸러 "미완 선행"으로 안 센다 — 안 그러면 조각이 영원히 안 없어지는
    유령 차단이 된다(어느 이슈 화면에서도 안 보이니 풀 방법이 없다,
    코드리뷰 공급 스윕).

    **보관(archived_until)은 안 거른다**(이슈 #712) — 이 판의 함정이 정확히
    여기다. 보관한 선행을 "미완 선행"에서 빼면 후행의 칩이 ⛔ 에서 🟢 로
    뒤집혀 자동 발사된다. 즉 보관이 곧 차단 해제가 된다.

    `d.proposed=0` 도 거른다(이슈 #703) — AI 가 제안만 하고 사람이 아직
    확정하지 않은 선행까지 미완 선행으로 세면, 분류 칩(triage_chip)이 사람
    승인 전에 이슈를 ⛔ 로 세워 자동 발사가 멎는다. 제안 상태 선행은
    `proposed_deps_map` 이 따로 준다(판정 칸의 × 지우기 칩용) — 둘을 한
    지도에 합치지 않는 이유는 승인 전/후가 서로 다른 화면 요소(경고 알약
    vs 지우기 칩)로 갈리기 때문이다."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    out = {}
    for r in conn.execute(
            f"SELECT d.issue_id, d.dep_id FROM issue_dep d "
            f"JOIN issue_task b ON b.id = d.dep_id "
            f"WHERE d.issue_id IN ({ph}) AND b.state != 'done' "
            f"AND d.proposed=0 "
            f"ORDER BY d.dep_id", ids):
        out.setdefault(r["issue_id"], []).append(r["dep_id"])
    return out


def open_decisions_map(conn, ids):
    """{issue_id: [{"title": 결정 제목}, …]} 일괄 조회 — open_blockers_map 과
    같은 계약(행 수와 무관하게 쿼리 1회, N+1 금지). 옆의
    `open_decision_counts` 가 이미 있지만 그건 **개수뿐**이다 — 분류 칩
    (triage_chip)의 사유는 결정 **제목**이라 카운트로는 못 채운다.
    `open_decision_counts` 는 기존 `{dec}` 알약이 그대로 쓰므로 건드리지
    않는다(이슈 #703 — 이 함수와는 모양이 다른 별개의 것). `state='open'`
    만 본다 — 답이 이미 난 결정을 사유로 내면 사람을 답할 것 없는 화면으로
    보낸다(open_decision_counts 와 같은 이유). `seq` 오름차순 — 먼저 연
    결정이 칩 사유로 먼저 뜬다."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    out = {}
    for r in conn.execute(
            f"SELECT issue_id, title, body FROM issue_decision "
            f"WHERE issue_id IN ({ph}) AND state='open' "
            f"ORDER BY issue_id, seq", ids):
        out.setdefault(r["issue_id"], []).append({"title": r["title"], "body": r["body"]})
    return out


def proposed_deps_map(conn, ids):
    """{issue_id: [제안된(proposed=1) dep id…]} 일괄 조회 — open_blockers_map
    과 같은 계약(N+1 금지)이지만 정반대 필터다. `open_blockers_map` 이 이제
    `d.proposed=0` 만 보므로(위 docstring 참고) 제안 상태 선행은 그 지도에
    없다 — 판정 칸의 × 지우기 칩이 이 목록을 따로 봐야 그 이슈가 어떤
    선행을 굳힐지 보여줄 수 있다(이슈 #703). 조각 거름은 open_blockers_map
    과 같은 이유로 그대로 둔다(제안이 조각을 가리키면 화면 어디서도 못
    보여줄 칩이 된다)."""
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    out = {}
    for r in conn.execute(
            f"SELECT d.issue_id, d.dep_id FROM issue_dep d "
            f"JOIN issue_task b ON b.id = d.dep_id "
            f"WHERE d.issue_id IN ({ph}) AND d.proposed=1 "
            f"ORDER BY d.dep_id", ids):
        out.setdefault(r["issue_id"], []).append(r["dep_id"])
    return out


# 분류 칩(이슈 #703 spec §4.1) — 목록 한 줄이 「누가 막고 있나」를 말한다.
# `blocked` 라는 말은 안 쓴다: claude_run.blocked_transitions 와
# 세션 목록의 `blocked`(`sessionlist`)가 이미 *세션* 상태로 쓰고 있어, 같은 낱말이
# 두 층에서 다른 것을 가리키면 로그를 읽는 사람이 매번 어느 쪽인지 되묻는다.
CHIPS = ("ready", "wait", "mine", "untriaged")
CHIP_LABEL = {"ready": "바로가능", "wait": "대기",
              "mine": "내 차례", "untriaged": "미판정"}
# 종료 유형(이슈 #703 spec §6.3) — 글로벌 룰이 정한 셋을 컬럼으로 내린 것.
END_KINDS = ("완료", "절단", "인계")


def known_refs(conn, *texts):
    """글들에 든 이슈 번호 중 **실존하는 것만** — 쿼리는 한 번이다(이슈 #715).

    `ui.issue_refs` 로 후보를 모아 `issue_meta_map` 에 한 번 묻는다. 화면마다
    같은 다섯 줄을 베끼지 않으려고 여기 둔다 — 베끼면 한 곳만 조용히 N+1 로
    남는다. 화면은 이 결과를 `ui.link_refs(escaped, known)` 에 그대로 넘긴다.

    조회가 실패하면 **아무것도 링크하지 않는다**(빈 집합) — 없는 곳으로 보내는
    링크는 없느니만 못하고, 링크 하나 때문에 화면을 죽이지도 않는다.

    `ui` 는 함수 안에서 들인다 — 데이터 층이 화면 층을 module import 로
    끌어오지 않게 한다(`codeview` 의 `import livediff` 와 같은 관용구)."""
    import ui
    ids = set()
    for t in texts:
        ids |= ui.issue_refs(t)
    if not ids:
        return set()
    try:
        return set(issue_meta_map(conn, ids))
    except Exception:  # noqa: BLE001 — 링크 하나 때문에 화면을 죽이지 않는다
        return set()


def issue_meta_map(conn, ids):
    """{issue_id: {"title", "end_kind"}} 일괄 조회(이슈 #703 Task 7) —
    `open_blockers_map`·`open_decisions_map`·`proposed_deps_map` 과 같은
    계약: 행 수와 무관하게 쿼리 1회, N+1 금지.

    **`issue` 표를 직접 본다 — `issue_task` 뷰가 아니다.** 이 함수가
    대체한 옛 경로(`_titles`(recent.py)가 id 마다 부르던 `tracker.get`)가
    바로 그 표를 본다(`SELECT * FROM issue WHERE id=?`) — 그 동작을
    그대로 유지한 것이지 새로 고른 것이 아니다(컨트롤러 판정 — Task 7
    리뷰가 실측으로 확인). `issue_task` 는 `SELECT * FROM issue WHERE
    kind <> 'idea'` 라서, 좁히면 조각(kind='idea')이 가리키는 이벤트의
    제목이 사라지고 `/recent` 가 그 행을 `#N(삭제됨)` 으로 잘못 그린다 —
    이건 회귀지 수리가 아니다.

    (주의: `indexer.py:_tracker_docs` 는 겉보기엔
    같은 "표 직독"이지만 **목적이 반대**다 — 그쪽은 `kind` 를 직접 봐서
    조각을 **걸러 낸다**. 이 함수는 조각을 **통과시킨다**. 유추 근거로
    쓰지 마라 — 리뷰가 실측으로 잡은 오류.)

    `tests/test_inbox_leak.py::test_no_new_raw_list_queries` 의 allow
    목록에 이 함수 이름으로 올렸다 — 정확성은 `tests/test_end_kind_
    render.py::test_recent_shows_fragment_title_not_deleted_via_raw_
    issue_table` 가 지킨다(조각 하나를 실제로 `/recent` 에 그려 제목이
    살아 있는지 직접 잰다)."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    return {r["id"]: {"title": r["title"], "end_kind": r["end_kind"]}
            for r in conn.execute(
                f"SELECT id, title, end_kind FROM issue WHERE id IN ({ph})",
                ids)}


def triage_chip(row, open_decisions, open_deps):
    """이슈 한 건의 칩과 사유. **저장하지 않는다 — 매 렌더에서 계산한다.**

    저장하면 낡는다: #367 이 머지되는 순간 #375 는 아무도 안 건드려도 ⛔ 에서
    🟢 이 돼야 하는데, 컬럼이면 그 순간을 누가 갱신할지를 또 정해야 한다.

    입력은 셋이다 — 이슈 행(dict/Row), 그 이슈의 **열린** 결정 목록,
    그 이슈의 **미종결이고 proposed=0 인** dep id 목록. 뒤의 둘은 호출자가
    일괄 조회로 넘긴다(open_blockers_map 이 이미 N+1 없이 있다). 행에 본문이 없으면 예약(1-3)만 못 본다.

    판정 순서가 곧 계약이다. 위에서부터 처음 맞는 것이 답이다."""
    state = (row["state"] or "") if not isinstance(row, dict) else row.get("state", "")
    owner = (row["owner"] or "") if not isinstance(row, dict) else row.get("owner", "")
    tags = (row["tags"] or "") if not isinstance(row, dict) else row.get("tags", "")
    # 1. hold 는 담당과 무관하게 사람 차례다. 실측(2026-09-19) hold 12건은
    #    12/12 가 owner='' 라, owner 검사를 먼저 두면 그 12건이 전부 ⬜ 로
    #    서서 사용자가 이미 자기 몫인 줄 아는 것을 43건에 더해 55건 훑는다.
    if state == "hold":
        return "mine", "보류"
    # 1-1. 팀 콘솔로 옮기는 중(태그 `hold:migrate`, 이슈 #1165 A8). 어느 발사 길도 이 이슈를 안 띄운다 — 🟢 로
    #      세우면 대기열 tick 이 선점(open→doing)했다가 그 거절로 `hold:no-launch` 를 달고 열림으로 되돌려, export 가
    #      담고 seal 이 「옮기기 직전 상태」로 적을 것을 기계가 바꾼다. 담당·결정보다 위인 것은 옮기기가 끝나야 풀리기 때문이다.
    tagset = set(norm_tags(tags).split(",")) if tags else set()
    if MIGRATE_HOLD_TAG in tagset:
        return "wait", "옮기는 중"
    # 1-2. 사람이 띄울 판(태그 `hold:no-launch`, 이슈 #1481 — 세션이 그렇게 넘겼거나 예약을 취소했다). 🟢 로 세우면 대기열
    #      tick 이 10분마다 골랐다 막힌다. 담당이 비어도 판정보다
    #      먼저 이 사유를 보인다 — 세션이 일부러 멈춘 판이라, 판정만 보고 「클로드」를 누르면 표식이 떨어진 채 뜬다.
    # 1-2a. 위임 처분 「등록만」이 띄우지 않고 둔 판(태그 `위임대기`, 이슈 #1963 설계 6.3)이고 담당이 비었으면
    #       판정 차례다 — 1-2 갈래로 「사람이 띄울 판」을 세우면 할 일 화면의 「판정할 차례」 줄에 안 서서 맡길 거리로
    #       가는 길이 없다. 거기서 맡기면 표식이 떨어지고 `[위임 되돌림]` 이 남는다(`issues._mark_doing`). 대기열은 `untriaged` 를
    #       고르지 않으므로 1-2 가 막던 자동 발사도 그대로 막힌다.
    # 1-2b. 단, 이슈 조정자가 스스로 승인한 조각은 판정 대상이 아니고 사람이 띄울 판도 아니다 —
    #       보류가 풀리면 이슈 조정자가 띄운다 — 사람 차례가 아니라 기다림이다. 내 할 일에는 안내 행으로만 선다(이슈 #20306,
    #       `todos_model.mine_issues` 가 이 사유를 따로 넣는다)
    if DISPOSE_HOLD_TAG in tagset and coord_held(row):
        return "wait", COORD_HOLD_WORD
    if DISPOSE_HOLD_TAG in tagset and not owner:
        return "untriaged", "위임 처분 요약 대기"
    if NO_LAUNCH_TAG in tagset:
        return "mine", "사람이 띄울 판"
    # 1-3. 예약(이슈 #20018) — 그날 관제소가 띄우고, 지난 예약은 사람이 누른다. 어느 쪽도 대기열 몫이 아니고 판정할
    #      것도 없어 담당보다 먼저 본다. 열린 결정이 있으면 아래로 넘긴다 — 답할 것이 예약에 가려지면 안 된다(사슬 판정도
    #      결정이 먼저다). 이슈 행만 읽으므로 장부의 깨움 기록까지 보는 화면 판정(`chain_state.kind_of`)은 따로다.
    if state != "done" and not open_decisions:
        import reserve     # 지연 import — reserve 가 tracker 를 싣는다
        today = today_str()
        resv = reserve.of_row(row, today)
        if resv is not None:
            return "wait", reserve.word(resv, today)
    # 2. 판정 전에는 나머지를 안 본다 — 먼저 할 일은 판정이다.
    if not owner:
        return "untriaged", ""
    # 3. 열린 결정은 사람이 *지금* 답할 수 있다. 의존이 걸려 있어도 답은
    #    먼저 받아 두는 편이 낫다 — 그래서 4번보다 위다.
    if open_decisions:
        first = open_decisions[0]
        title = first.get("title", "") if isinstance(first, dict) else (first["title"] or "")
        return "mine", title
    # 4. 미종결 dep. proposed=1 은 호출자가 이미 걸러 넘긴다.
    if open_deps:
        return "wait", f"#{open_deps[0]} 대기"
    # 5. 조건 재개 태그. 배치가 조건이 풀리면 알아서 깨운다.
    if "wait:push" in tagset:
        return "wait", "push 대기"
    if "wait:merge" in tagset:
        return "wait", "머지 대기"
    # 6. 사람 몫. 4번보다 아래인 것은 의존이 안 풀린 동안에는 사람이 직접
    #    해도 못 하기 때문이다.
    if owner == "me":
        return "mine", "내가 함"
    # 7. owner='claude' 이고 아무것도 안 막는다 — 배치가 띄울 수 있다.
    return "ready", ""


def _row_get(row, key, default=""):
    """dict 와 sqlite3.Row 를 같은 문법으로 읽는다(이슈 #710).

    `triage_chip`(:2968-2970)이 같은 일을 인라인 세 줄로 한다 — 그쪽은
    **안 건드렸다**. 이 판의 경계 밖이라 남겨 둔 것이고, 합쳐야 할 중복으로
    누적 정리에 올라 있다. 여기 오는 행은 dict 와 Row 둘 다다."""
    if isinstance(row, dict):
        return row.get(key, default)
    try:
        return row[key] if row[key] is not None else default
    except (IndexError, KeyError):
        return default


def unblocked_by_done(conn, iid):
    """iid 를 선행으로 기다리던 열린 이슈 중 미완 선행이 0 이 된 행들 —
    iid 가 done 으로 바뀐 **뒤** 부른다(해제 알림 대상, 일부만 풀린 건 제외).

    보관분도 그대로 센다(이슈 #712) — 미완 선행이 몇 개 남았나는 사실이라
    보관 여부로 달라지지 않는다.

    두 조인 모두 `issue_task` 를 본다(코드리뷰 공급 스윕) — 바깥은 조각이
    "방금 풀렸다"는 알림 대상이 되지 않게, 안쪽(잔여 미완 선행 존재 검사)은
    조각이 open_blockers_map 과 같은 이유로 유령 차단을 만들지 않게.

    두 자리 모두 확정 선행(`proposed=0`)만 센다(#736 2항, 이슈 #1763) — `open_blockers_map` 과 같은 잣대다.
    제안만 된 선행이 닫혔다고 「풀렸다」고 알리면 막은 적 없는 이슈에 알림이 가고(그 닫힘에 `wait:merge` 대기자
    발사까지 붙는다), 열린 제안 선행을 미완으로 세면 칩은 이미 🟢 인데 해제 알림이 안 간다."""
    return [r for r in conn.execute(
        "SELECT i.id, i.title FROM issue_dep d "
        "JOIN issue_task i ON i.id = d.issue_id "
        "WHERE d.dep_id=? AND d.proposed=0 AND i.state != 'done'", (iid,))
        if not conn.execute(
            "SELECT 1 FROM issue_dep d2 JOIN issue_task b ON b.id = d2.dep_id "
            "WHERE d2.issue_id=? AND d2.proposed=0 AND b.state != 'done' LIMIT 1",
            (r["id"],)).fetchone()]


# 닫힘 뒤 사실(이슈 #734). 지금은 칸이 하나다 — 사실만 돌려주고 알림은
# 호출자가 낸다(issues._emit_unblocked).
DoneFacts = collections.namedtuple("DoneFacts", "unblocked")


def done_facts(conn, iid, *, exclude=()):
    """iid 가 done 이 된 **뒤** 호출자가 모으는 사실(이슈 #734).

    `unblocked` 는 선행이 전부 풀린 열린 이슈의 `(id, title)` list 다.
    `unblocked_by_done` 의 행에서 `exclude` 에 든 id 를 뺀다. plan.py 정체
    판정이 같은 일괄에서 함께 닫히는 이슈를 빼는 자리다.

    예외를 잡지 않는다. 수집 실패를 [] 로 접을지 500 으로 낼지는 호출자
    다섯 곳이 각자 정해 왔고, 그 차이를 통일하는 것은 #736 이다. 여기서
    잡으면 그 차이가 말없이 사라진다."""
    return DoneFacts(unblocked=[(r["id"], r["title"])
                                for r in unblocked_by_done(conn, iid)
                                if r["id"] not in exclude])


def dep_candidates(conn, iid):
    """선행 select 후보 — 열린 이슈에서 자신·기존 선행·순환 유발을 뺀 목록
    (최신 먼저). parent_candidates 와 같은 자리에서 쓰인다."""
    if get(conn, iid) is None:
        return []
    skip = _dep_ancestors(conn, iid) | {iid} \
        | {r["id"] for r in deps_of(conn, iid)}
    return [r for r in conn.execute(
        "SELECT id, title, state FROM issue_task "
        "WHERE state != 'done' ORDER BY id DESC") if r["id"] not in skip]


_PRIO_IDX = {"high": 0, "normal": 1, "low": 2}


def collapse_chains(conn, rows, *, keep=frozenset()):
    """목록 행들을 접는다 — 사슬의 열린 이슈마다 한 행이고 닫힌 이슈는 그 뒤에 접힌다(`split_rows`, 이슈 #30 4항 → #20653).

    닫힌 구성원은 번호가 가장 작은 열린 이슈의 행이 진다. 사슬 전체가 done 이면 root 한 행이다. 정렬 키는 **root** 의
    rank·prio·due·id — reorder 가 root rank 를 저장하는 계약(make_next 의
    root 미러링 포함)과 일치시킨다. 붙는 키: `_rep_state`(그 행 이슈의 상태)·`_chain_n`(그 행에 접힌 다른 이슈 수),
    `_root_id`·`_root_title`(표시 행이 root 가 아닐 때만), `_open_n`(그 행이 진 미완 수), 사슬이 두 행 이상으로 서면 `_fold`(그 행이 지는
    구성원 id 집합).

    keep: 닫혔는데 일이 안 끝난 처음 이슈 id(이슈 #20134 판단 41·45, `flow.collect` 만 준다). 그 사슬의 표시 행이 그
    이슈가 아니면 접지 않고 제 행 하나(`_work_keep` 참, 사슬 구성원은 자기뿐)를 더 낸다(`detached`). 사슬 행은 그 이슈를 구성원으로 세지
    않는다 — 고정·결정이 두 행에 함께 서지 않게(이슈 #20657). 그 이슈의 세션·머지 요청은 첫 열린 이슈의 행이 지고, 그 행의 `_carry`(번호 집합)가
    그것을 말한다."""
    out, seen = [], set()
    today = today_str()
    for r in rows:
        root_id = chain_root_id(conn, r["id"])
        if root_id in seen:
            continue
        seen.add(root_id)
        chain = chain_of(conn, root_id)
        if not chain:
            continue
        root = chain[0]
        own = split_rows(chain, today)
        # 닫혔는데 일이 안 끝난 처음 이슈(이슈 #20134) — 열린 구성원 행 뒤에 접히면 「일 아직」 행이 설 자리가 없다
        alone = detached(chain, keep, today)
        for m in chain:
            if m["id"] in alone:
                solo = dict(m)
                solo.update(_rep_state="done", _chain_n=1, _open_n=0, _work_keep=True, _fold={m["id"]},
                            _pinned=1 if m.get("pinned") else 0,
                            _pin_rank=m.get("pin_rank") if m.get("pinned") else None,
                            _auto=is_auto(m),
                            _sort=(m["rank"] is None, m["rank"] if m["rank"] is not None else 0,
                                   _PRIO_IDX.get(m["prio"], 1), m["due"] is None, m["due"] or "", -m["id"]))
                out.append(solo)
        # 보관 중인 구성원은 행이 될 수 없다(이슈 #712) — `chain_of` 가 사슬을 새로 읽으므로 가만두면 목록에서 뺀 행을 도로 끌어온다.
        # 미완이 전부 보관 중이면 `own` 이 비어 사슬이 통째로 빠진다. root 로 떨어뜨리지 마라 — 완료된 root 가 사슬의 현재 상태인 양 선다
        for iid in own:
            part = row_part(chain, iid, today, alone)
            disp = next(m for m in part if m["id"] == iid)
            if alone and iid == own[0]:
                disp["_carry"] = alone
            if len(own) > 1 or alone:
                disp["_fold"] = {m["id"] for m in part}
            if iid != root["id"]:
                disp["_root_id"], disp["_root_title"] = root["id"], root["title"]
                disp["_root_is_req"] = root.get("is_req") or 0   # 굵은 제목(시작점)의 「요건」 알약(이슈 #1556)
            disp["_open_n"] = sum(1 for m in part if m["state"] != "done" and not ((m["archived_until"] or "") > today))
            # PIN(이슈 #70 8항) — 그 행 구성원 어느 하나라도 핀이면 행이 핀이다. 접힌 구성원의 핀이 안 보이면 "핀 꽂았는데
            # 목록에서 사라졌다"가 된다. 떼어 낸 처음 이슈의 고정은 제 행이 진다(`part` 에 없다)
            pinned = [m for m in part if m.get("pinned")]
            disp["_pinned"] = 1 if pinned else 0
            # 고정 구획 안 차례(이슈 #20011) — 고정 구성원 pin_rank 의 최솟값(없으면 None, `pin_key` 가 앞에 세운다 — 옛 고정)
            disp["_pin_rank"] = min((m["pin_rank"] for m in pinned if m.get("pin_rank") is not None), default=None)
            # 세션이 연 이슈(이슈 #20259 설계 4.4) — 그 행 구성원이 **모두** `auto` 일 때만 `auto` 다. 하나라도 사람 쪽이면 사람 쪽 —
            # 사람이 바란 일이 세션 후속 뒤에 접혀 목록에서 사라지면 안 된다
            disp["_auto"] = all(is_auto(m) for m in part)
            disp["_rep_state"], disp["_chain_n"] = disp["state"], len(part) - 1
            disp["_sort"] = (root["rank"] is None,
                             root["rank"] if root["rank"] is not None else 0,
                             _PRIO_IDX.get(root["prio"], 1),
                             root["due"] is None, root["due"] or "", -root["id"])
            out.append(disp)
    out.sort(key=lambda r: (r["_rep_state"] == "done",) + r["_sort"])
    return out


def size_sessions_mismatch(size, sessions):
    """size(시간 축)·sessions(판 수 축) 어긋남 판정(순수 — 이슈 #115 D3).

    S인데 2판+, M인데 3판+ 면 True — 시간은 짧다면서 판이 많은 감사·조사형
    이슈를 집는 표식이다. L은 판 수와 무관(큰 일이 여러 판인 것은 정상).
    어느 한쪽 미산출(NULL)이면 False. issues.py·plan.py가 공유한다."""
    if not size or not sessions:
        return False
    try:
        n = int(sessions)
    except (TypeError, ValueError):
        return False
    return (size == "S" and n >= 2) or (size == "M" and n >= 3)


def is_stale(row, day=None):
    """open 이고 updated 로부터 STALE_DAYS 초과 경과(정확히 STALE_DAYS 는 아직
    아니다 — 초과만 참, 경계 포함 안 함). 요건(`is_req`)은 사용자가 전달했다고 판단할 때까지 열려 있는 것이 정상이라
    오래 열렸다고 경고하지 않는다(이슈 #1556)."""
    if row.get("state") != "open" or row.get("is_req"):
        return False
    d = day or today_str()
    upd = (row.get("updated") or "")[:10]
    if not upd:
        return False
    try:
        limit = _dt.date.fromisoformat(upd) + _dt.timedelta(days=STALE_DAYS)
    except ValueError:
        return False               # 손상된 updated 는 "정체 아님"으로 — 행 단위 격리
    return _dt.date.fromisoformat(d) > limit


def add_log(conn, iid, text, *, src=None, at=None, commit=True, src_mid=""):
    """로그 한 줄. `src` 는 `create()` 와 **같은 계약**이다(이슈 #619 7단계) —
    안 주면 `_src_now()` 가 유도하고, 웹 요청이면 라우트가 심어 둔 값이 잡힌다.
    `at` 은 그 줄의 원래 시각(`_now()` 꼴)이고 없으면 지금이다 — 팀 서버에서 받은 덧붙는 행이 서버 시각을 그대로
    갖게 한다(이슈 #2294 판 B 3.3). `commit=False` 면 커밋하지 않는다 — 부르는 쪽 트랜잭션 안에서 쓰는 담당 문턱
    (`teamsync.launch_gate(conn=…)`, 판 C 3.9)이 쓴다.

    이슈 출처와 한 벌인 이유: 로그는 이슈보다 훨씬 자주 늘고, "이 줄을 누가
    남겼나" 를 못 가르면 결정 로그가 사람 판단인지 세션 보고인지가 섞인다.

    `src_mid` 는 이 줄을 남기게 한 사람 글의 번호다(이슈 #20161 판 2, 꼴 밖이면 빈 값)."""
    text = (text or "").strip()
    if not text:
        return None
    s_kind, s_detail, s_session = _src_value(src)
    cur = conn.execute(
        "INSERT INTO issue_log(issue_id,at,text,src_kind,src_detail,src_session,src_user,src_mid)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (iid, at or _now(), text, s_kind or "direct", s_detail, s_session, src_user_now(), _mid_ok(src_mid)))
    if commit:
        conn.commit()
    return cur.lastrowid


def logs(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_log WHERE issue_id=? ORDER BY id DESC", (iid,))]


def log_update(conn, iid, lid, text):
    """댓글·결정 로그 한 건 수정(이슈 #142 3항). 빈 본문은 거절 — 지우려면
    log_delete 를 명시로 불러야 한다(빈 저장이 곧 삭제면 오탭이 기록을 지운다).

    WHERE 에 issue_id 를 함께 거는 이유: lid 는 URL 에서 온 전역 일련번호라,
    이슈 경계를 안 걸면 다른 이슈의 로그를 이 이슈 화면에서 고칠 수 있다
    (log_delete·launch_sched_cancel 도 같은 계약). 팀 이슈의 서버에 간 로그는 고치지 않는다(`TeamRecordLocked`)."""
    refuse_team_locked(conn, "issue_log", iid, lid)
    text = (text or "").strip()
    if not text:
        return False
    cur = conn.execute("UPDATE issue_log SET text=? WHERE id=? AND issue_id=?",
                       (text, lid, iid))
    conn.commit()
    return cur.rowcount > 0


def log_delete(conn, iid, lid):
    """로그 한 건 지우기 — 팀 이슈의 서버에 간 로그는 지우지 않는다(`TeamRecordLocked`, 이슈 #2294 판 C 3.3)."""
    refuse_team_locked(conn, "issue_log", iid, lid)
    cur = conn.execute("DELETE FROM issue_log WHERE id=? AND issue_id=?",
                       (lid, iid))
    conn.commit()
    return cur.rowcount > 0


# ------------------------------------------------- 세션 예약 발사(이슈 #142)

def launch_sched_add(conn, iid, at, prompt="", model="opus", effort="-",
                     ctx_max=70, auto_next=0, skip_perms=0, notify=0,
                     perm_mode="", pc=""):
    """예약 등록. at 는 'YYYY-MM-DDTHH:MM'(datetime-local) — 검증은 호출자
    (issues.handle_session_launch)가 한다. prompt 빈 값 = 발사 시점 재생성. `pc` 는 띄울 PC(''=관제소 PC)다."""
    cur = conn.execute(
        "INSERT INTO launch_sched(issue_id,at,prompt,model,effort,ctx_max,"
        "auto_next,skip_perms,notify,perm_mode,created,pc)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (iid, at, prompt, model, effort, int(ctx_max), int(auto_next),
         int(skip_perms), int(notify), perm_mode or "", _now(), pc or ""))
    conn.commit()
    return cur.lastrowid


def launch_scheds_pending(conn, iid=None):
    """미발사·미취소 예약 목록(이른 시각 먼저). iid 를 주면 그 이슈만."""
    q = ("SELECT * FROM launch_sched WHERE fired_at IS NULL"
         " AND canceled_at IS NULL")
    args = ()
    if iid is not None:
        q += " AND issue_id=?"
        args = (iid,)
    return [dict(r) for r in conn.execute(q + " ORDER BY at, id", args)]


def launch_sched_cancel(conn, iid, sid):
    """예약 취소 — 이미 발사됐거나(fired_at) 취소된 행은 건드리지 않는다."""
    cur = conn.execute(
        "UPDATE launch_sched SET canceled_at=? WHERE id=? AND issue_id=?"
        " AND fired_at IS NULL AND canceled_at IS NULL", (_now(), sid, iid))
    conn.commit()
    return cur.rowcount > 0


def launch_sched_claim(conn, sid):
    """발사 직전 CAS — fired_at 을 먼저 박아 이 예약을 선점한다. False 면
    다른 tick 이 이미 잡았거나 그새 취소된 것이다(중복 발사 차단이 계약)."""
    cur = conn.execute(
        "UPDATE launch_sched SET fired_at=?, result='발사 중' WHERE id=?"
        " AND fired_at IS NULL AND canceled_at IS NULL", (_now(), sid))
    conn.commit()
    return cur.rowcount > 0


def launch_sched_result(conn, sid, result):
    conn.execute("UPDATE launch_sched SET result=? WHERE id=?",
                 ((result or "")[:400], sid))
    conn.commit()


def add_session(conn, iid, tmux, claude_sid="", bg_id="", auto_next=0,
                ctx_max=70, model="", effort="", skip_perms=0, notify=0,
                auto=False, perm_mode="", origin="launch", user=None, launch_by="", pc="", at="", once=False):
    """발사 기록. `tmux` 는 표시용 라벨, `bg_id` 가 실행 키다(스키마 주석 참조).
    claude_sid(전체 uuid)는 `/ai` 대화 딥링크용이라 못 구해도 발사는 성공이다 —
    빈 값으로 남기고 화면이 링크만 생략한다. auto_next·ctx_max·model·effort·
    skip_perms 는 발사 옵션 박제(이슈 #30·#45) — 후속 자동 이어발사가 이 값을
    승계한다. notify(스펙 2026-08-17 D)는 blocked 알림 대상 표시. auto=True 면
    세션 이벤트를 `auto_launch`, 아니면 `launch` 로 같은 트랜잭션에 남긴다
    (detail=tmux 라벨 — 알림·피드 화면이 어떤 세션이 왜 떴는지 구분하는 근거).
    origin 은 관제소가 띄운 두 갈래뿐이다 — 'launch'(회차)·'repair'(머지 수리,
    이슈 #841). 손으로 붙이는 값은 attach_session 몫이라 여기서 받으면 ValueError.

    사람 칸(팀 콘솔 P3): `user_id` 는 발사를 시킨 사람 — `user` 를 안 주면 스레드에 심긴 사람이고, 자동
    이어발사·`wait:*` 재개는 부른 쪽이 앞 세션의 사람을 넘긴다. 실행기 칸(`executor_id`)은 빈 값이다.

    `launch_by` 는 자동 발사가 지난 길이다(이슈 #20076, 스키마 주석) — 사람이 띄운 발사는 빈 값이다.

    `pc` 는 세션이 사는 PC 다(이슈 #20676, ''=관제소 PC). `at` 은 띄운 때(`_now()` 꼴)이고 없으면 지금이다 — 뒤늦게 알게 된 회차를 제 차례에 세운다.
    `once` 면 그 세션이 이미 이 이슈의 발사 행일 때 아무것도 안 적고 그 행의 id 를 낸다 — 다리로 띄운 회차는 띄운 쪽과 정산(`issues.bind_settled`)
    가운데 늦은 쪽이 물러난다. 부르는 쪽은 정산이 볼 수 있는 띄우기에만 준다. 다리를 안 지난 띄우기는 늘 한 행을 더한다."""
    if origin not in ("launch", "repair"):
        raise ValueError(f"add_session 의 origin 이 아니다: {origin!r}")
    who = user if user is not None else src_user_now()
    cur = conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
        "auto_next,ctx_max,model,effort,skip_perms,notify,perm_mode,origin,"
        "user_id,executor_id,launch_by,driver,pc)"
        + (" SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?"
           " WHERE NOT EXISTS (SELECT 1 FROM issue_session WHERE issue_id=? AND bg_id=? AND origin='launch')" if once and bg_id else
           " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"),
        (iid, tmux, claude_sid, at or _now(), bg_id,
         1 if auto_next else 0, int(ctx_max), model or "",
         "" if effort == "-" else (effort or ""), 1 if skip_perms else 0,
         1 if notify else 0, "" if perm_mode == "-" else (perm_mode or ""),
         origin, who, "", launch_by or "", driver_of_bg(conn, bg_id), _wrote_pc(pc),
         *((iid, bg_id) if once and bg_id else ())))
    if not cur.rowcount:
        conn.commit()
        return conn.execute("SELECT id FROM issue_session WHERE issue_id=? AND bg_id=? AND origin='launch' ORDER BY id DESC LIMIT 1",
                            (iid, bg_id)).fetchone()[0]
    _event(conn, "auto_launch" if auto else "launch", iid, bg_id or "", tmux)
    if origin == "launch" and (not auto or launch_by == "hand") and not driver_of_bg(conn, bg_id):
        unpin_driver(conn, iid, commit=False)       # 사람이 Claude 로 띄웠다 — 상자의 글을 넘기기로 한 것이다(이슈 #20637)
    conn.commit()
    return cur.lastrowid


def attach_session(conn, iid, bg_id, meta, origin="attach", pc=""):
    """이미 도는(또는 돌았던) 세션을 이슈에 붙인다 — 이슈 #378.

    `add_session` 과 갈린다: 저건 **관제소가 방금 띄운** 세션의 발사 기록이라
    발사 옵션을 박제하고 `bg_launch` 원장과 짝을 이룬다. 이건 사람이 손으로
    띄운 세션을 사후에 잇는 것이라 옵션이 없고 원장에도 안 들어간다(15분
    정리 대상이 아니다 — `owned_bg_ids` 는 `origin='launch'` 만 읽는다).

    `created` 에 **세션이 실제로 시작한 시각**을 넣는다(붙인 시각이 아니다).
    회차가 만진 커밋의 경계가 이 값이라(`commits_in_session`), 붙인 시각을
    넣으면 그 세션이 한 일이 통째로 경계 밖으로 밀린다.

    같은 (세션, 이슈) 쌍은 **멱등**이다 — 커밋 훅이 커밋마다 도는데 매번 행이
    늘면 회차가 커밋 수만큼 생긴다. 먼저 붙은 출처를 덮지도 않는다(말로 붙인
    것을 나중 커밋이 'commit' 으로 바꾸면 사람이 한 일이 지워진다).

    **그 멱등을 지키는 것은 아래 SELECT 가 아니라 표의 제약**
    (`idx_sess_attached_bg`)이다 — SELECT→INSERT 사이는 원자적이지 않아
    스레드 둘이 겹치면 같은 쌍이 여러 행이 됐다(실측: 6스레드×12회 중 4회).
    SELECT 는 흔한 길을 싸게 처리하고, 겹친 순간은 IntegrityError 를 받아
    이미 들어간 행을 낸다.

    **조각(kind='idea')·없는 이슈엔 못 붙인다 — `None` 반환**(코드리뷰
    Important 2). `issues_of_session` 은 조각을 가리는 `issue_live` 뷰를
    INNER JOIN 한다 — 조각이 `attached_at` 최솟값(이 함수 자신의 "주 이슈"
    계약)으로 가장 먼저 붙으면 그 행 자체가 조인 결과에서 통째로 사라져
    계약이 조용히 깨진다. 발사 경로(`issues.py:4475` 근방)의 동형 검사와
    대칭이지만, 그쪽엔 `preflight_origin`(인박스 발사 — 승격 전 조각에
    의도적으로 붙는 유일한 정상 경로)이 있어 그 경로만 비켜 간다. 손 붙이기엔
    그런 정상 경로가 없어 예외 없이 막는다. `None` 은 `tracker.create()` 와
    같은 관례(검증 실패는 예외가 아니라 반환값)이고, "없음"과 "조각" 두 사유를
    이 반환값 하나로 안 가른다 — 사람이 읽을 정확한 사유가 필요한 호출자
    (Task 4 CLI·API)는 `issues.py:4475` 처럼 **부르기 전에**
    `tracker.get(conn, iid)` 로 스스로 확인해 알맞은 문구를 고르고, 여기
    `None` 은 그 확인을 건너뛴 호출에 대한 마지막 방어선일 뿐이다.

    **나중에 승격되면**(조각이던 이슈가 `tracker.promote` 로 kind='normal'
    이 되면) 이 검사를 소급 적용하지 않는다 — `issue_live` 는 살아 있는 뷰
    (`kind<>'idea'`)라 승격 즉시 그 행이 조인 결과에 다시 나타난다. 다만 이
    함수가 조각을 이유로 거절한 호출은 애초에 행을 안 만드므로, 승격 뒤
    다시 (같은 bg_id·이슈로) 이 함수를 불러야 비로소 행이 생긴다 — 승격이
    "복구"하는 게 아니라, 거절 전에 이미 있었던 행이 있다면 그 행이 뷰
    조건을 다시 만족할 뿐이다.

    `pc` 는 세션이 사는 PC 다(이슈 #20676, ''=관제소 PC). 이미 붙은 행의 값은 안 덮는다."""
    irow = get(conn, iid)
    if irow is None or irow["kind"] == "idea":
        return None
    row = conn.execute(
        "SELECT id FROM issue_session WHERE issue_id=? AND bg_id=?",
        (int(iid), bg_id)).fetchone()
    if row is not None:
        return int(row["id"])
    try:
        cur = conn.execute(
            "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
            "origin,attached_at,driver,pc) VALUES(?,?,?,?,?,?,?,?,?)",
            (int(iid), (meta.get("name") or bg_id)[:80], meta.get("sid") or "",
             meta.get("started") or _now(), bg_id, origin, _now(), driver_of_bg(conn, bg_id), _wrote_pc(pc)))
    except sqlite3.IntegrityError:
        # 위 SELECT 와 이 INSERT 사이에 **다른 스레드가 같은 쌍을 넣었다**
        # (idx_sess_attached_bg). 멱등 계약은 여기서도 같다 — 그 행을 낸다.
        # 실패로 올리면 겹친 커밋 하나가 이유 없이 400/500 을 받는다.
        conn.rollback()
        row = conn.execute(
            "SELECT id FROM issue_session WHERE issue_id=? AND bg_id=?",
            (int(iid), bg_id)).fetchone()
        if row is None:
            raise           # 그 쌍이 없다 = 다른 제약이다. 삼키면 안 된다
        return int(row["id"])
    _event(conn, "attach", int(iid), bg_id, origin)
    if origin == "attach" and not driver_of_bg(conn, bg_id):
        unpin_driver(conn, int(iid), commit=False)
    conn.commit()
    return cur.lastrowid


def detach_session(conn, bg_id, iid=None):
    """붙인 것을 뗀다 — 지운 행 수. **발사분은 안 뗀다**(origin='launch'):
    관제소가 띄운 회차를 지우면 그 판의 이력이 사라진다."""
    sql = "DELETE FROM issue_session WHERE bg_id=? AND origin<>'launch'"
    args = [bg_id]
    if iid is not None:
        sql += " AND issue_id=?"
        args.append(int(iid))
    cur = conn.execute(sql, args)
    conn.commit()
    return cur.rowcount


def issues_of_session(conn, bg_id):
    """그 세션이 물고 있는 이슈들 — **첫 행이 주 이슈다**.

    주 이슈에 새 칸을 두지 않는다. `attached_at` 이 가장 이른 행이 주 이슈이고,
    발사분은 그 값이 빈 문자열이라 자연히 맨 앞에 온다(관제소가 발사해 놓은
    이슈가 나중에 붙인 이슈에 밀리면 안 된다). `created` 는 세션 시작 시각으로
    통일되어 행마다 같으므로 순서를 못 가른다.

    `issue` 표가 아니라 `issue_live` 뷰를 조인한다 — 조각(kind='idea')에
    세션이 잘못 붙는 사고가 나도 여기서 새지 않는다. `issue_task` 가 아닌 것은
    일반 대화(kind='chat')도 제 세션의 번호라서다 — 빠지면 깨우기 가드·인계·
    사용량이 그 세션을 이슈 없는 것으로 본다(이슈 #20544)."""
    return [dict(r) for r in conn.execute(
        "SELECT s.*, t.title, t.state, t.kind FROM issue_session s"
        " JOIN issue_live t ON t.id=s.issue_id WHERE s.bg_id=?"
        " ORDER BY s.attached_at, s.id", (bg_id,))]


def chat_bg_ids(conn, bg_ids):
    """`bg_ids` 가운데 일반 대화의 세션(이슈 #20544) — 대화에 붙었고, 커밋 제목으로 우연히 붙은 것 말고는 다른 이슈에 안 붙은 id.
    정리자(`batch.sweep_finished`)가 「턴이 끝나 막힌 대화」를 가르는 근거다. 커밋으로 붙은 이슈는 세지 않는다 — 대화가 코드를
    고치다 남의 커밋 접두로 이슈에 걸려도 그 세션은 여전히 대화다(`issues_of_session` 이 주 이슈를 고르는 규칙과 같다)."""
    ids = [b for b in dict.fromkeys(bg_ids) if b]
    if not ids:
        return set()
    return {r[0] for r in conn.execute(
        "SELECT s.bg_id FROM issue_session s JOIN issue_live t ON t.id=s.issue_id"
        f" WHERE s.bg_id IN ({','.join('?' * len(ids))}) GROUP BY s.bg_id"
        " HAVING SUM(t.kind=?)>0 AND SUM(t.kind<>? AND s.origin<>'commit')=0", (*ids, CHAT_KIND, CHAT_KIND))}


def sessions_for(conn, iid):
    """그 이슈의 회차 — 새것부터. **정렬은 시작 시각이다**(붙인 세션은 나중에
    등록되지만 먼저 시작했을 수 있다 — id 순으로 세면 회차 번호가 뒤집힌다)."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_session WHERE issue_id=?"
        " ORDER BY created DESC, id DESC", (iid,))]


def sessions_by_issue(conn, iids):
    """`sessions_for` 를 여러 이슈에 한 번에 — {이슈: [행]}, 회차가 없는 이슈는 빠진다."""
    out = {}
    for r in conn.execute("SELECT * FROM issue_session WHERE issue_id IN (SELECT value FROM json_each(?)) ORDER BY created DESC, id DESC",
                          (json.dumps(list(iids)),)):
        out.setdefault(r["issue_id"], []).append(dict(r))
    return out


def tags_by_issue(conn, iids):
    """{이슈: 태그 글} — 없는 번호는 빠진다."""
    return {r["id"]: r["tags"] or "" for r in conn.execute("SELECT id, tags FROM issue WHERE id IN (SELECT value FROM json_each(?))",
                                                           (json.dumps(list(iids)),))}


def session_of_sid(conn, sid):
    """세션 id 가 붙은 세션 행(dict) — `issue_session` 에서 `claude_sid` 가 같거나 `bg_id` 가 id 앞 8자인 행 가운데
    가장 새 행(id). 없거나 빈 id 면 None."""
    if not sid:
        return None
    r = conn.execute("SELECT * FROM issue_session WHERE claude_sid=? OR bg_id=?"
                     " ORDER BY id DESC LIMIT 1", (sid, sid[:8])).fetchone()
    return dict(r) if r is not None else None


def issue_of_sid(conn, sid):
    """세션 id 가 붙은 이슈 번호(`session_of_sid` 행의 이슈). 없거나 빈 id 면 None(이슈 #2112, 질문 카드가 이슈
    대화 면으로 가는지 가른다)."""
    r = session_of_sid(conn, sid)
    return r["issue_id"] if r is not None else None


def session_bgs_since(conn, since):
    """`since`(KST 문자열) 뒤에 시작한 회차의 bg id — 세션 목록 후보(이슈 #1024). 시작 순."""
    return [r["bg_id"] for r in conn.execute(
        "SELECT bg_id, MIN(created) c FROM issue_session WHERE bg_id<>'' AND created>=?"
        " GROUP BY bg_id ORDER BY c", (since,))]


def last_launch_session(conn, iid):
    """그 이슈의 최신 **발사**(`origin='launch'`) 행 — 없으면 `{}`.

    `sessions_for(...)[0]`(전체 중 최신 행)과 갈린다: 붙인 세션은 관제소가
    발사한 것이 아니므로 자동발사 판단(auto_next 게이트)의 근거가 될 수
    없다. `attach_session` 은 `auto_next` 를 안 채워 스키마 기본값 0 이 들어
    가는데, 그 행이 `sessions_for` 의 최신 행이 되는 순간 그 값을 그대로
    읽으면 붙이기 전엔 켜져 있던 다음 판 자동발사가 조용히 꺼진다.

    발사분이 없으면 최신 `origin='promote'` 행이다(이슈 #20080 — 팀으로 올리며 옛 번호의 묶음을 복사한 행). 단 발사분의
    복사 행만이다(`_promote_copy_sql`) — 붙인 세션에서 온 복사 행은 옵션 칸이 스키마 기본값이라 그 행으로 띄우면
    「빈 옵션 발사」다(`batch._decision_resume_opts`, 결정 580.6)."""
    row = conn.execute(
        "SELECT * FROM issue_session WHERE issue_id=? AND origin='launch'"
        " ORDER BY created DESC, id DESC LIMIT 1", (int(iid),)).fetchone()
    if row is None and _has_table(conn, "migrate_map"):
        row = conn.execute(
            f"SELECT * FROM issue_session s WHERE s.issue_id=? AND {_promote_copy_sql()}"
            " ORDER BY s.created DESC, s.id DESC LIMIT 1", (int(iid),)).fetchone()
    return dict(row) if row is not None else {}


# 발사분의 복사 행(이슈 #20080) — `s` 가 `origin='promote'` 행이고, 그 이슈가 봉한 옛 번호(대응표 `migrate_map` 의
# `seal`, `migrate.SEAL_KIND` — 같은 번호 봉함 행은 올린 것이 아니다)에 같은 bg 의 발사분이 있다(출처 목록은 부르는 쪽이
# 정한다 — 기본은 `origin='launch'`). bg 가 「어느 이슈에서든」 발사분인지로 재면 안 된다 — 이슈 A 에서 띄워 B 에 붙인
# 세션은 A 의 발사 행이 있어, B 를 올린 새 번호의 붙임 복사 행(옵션 칸이 스키마 기본값)이 발사분으로 새어 나간다.
# 대응표가 있을 때만 쓴다(`_has_table`).
def _promote_copy_sql(origins=("launch",)):
    ins = ",".join("'" + o.replace("'", "") + "'" for o in origins)       # 코드 상수만 온다
    return ("s.origin='promote' AND s.bg_id<>'' AND EXISTS (SELECT 1 FROM migrate_map m"
            " JOIN issue_session l ON l.issue_id=m.old_id"
            " WHERE m.kind='seal' AND m.new_id=s.issue_id AND m.old_id<>m.new_id"
            f" AND l.bg_id=s.bg_id AND l.origin IN ({ins}))")


def _has_table(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def is_launch_copy(conn, row, origins=("launch",)):
    """`row`(issue_session 행 dict)가 옛 번호의 `origins` 출처 행을 올리며 복사한 행(`origin='promote'`)인가 — 이슈 #20080.
    기본은 발사분(`launch`)의 복사다."""
    if (row or {}).get("origin") != "promote" or not row.get("id") or not _has_table(conn, "migrate_map"):
        return False
    return conn.execute(f"SELECT 1 FROM issue_session s WHERE s.id=? AND {_promote_copy_sql(origins)}",
                        (int(row["id"]),)).fetchone() is not None


def sealed_to(conn, iid):
    """팀으로 올려 봉한 개인 번호면 그 새 번호, 아니면 None(대응표가 없거나 같은 번호 봉함 행 — 이슈 #20080)."""
    if not _has_table(conn, "migrate_map"):
        return None
    r = conn.execute("SELECT new_id FROM migrate_map WHERE kind='seal' AND old_id=? AND new_id IS NOT NULL"
                     " AND new_id<>old_id", (int(iid),)).fetchone()
    return int(r[0]) if r is not None else None


def forward_sealed(conn, iid):
    """`iid` 가 팀으로 올려 봉한 번호면 새 번호, 아니면 `iid` 그대로(`sealed_to` 의 None 을 자기 번호로 바꾼 꼴) — 이슈 #20134.
    처음 쪽(`from_id`)은 늘 살아 있는 번호를 가리킨다."""
    new = sealed_to(conn, iid)
    return int(iid) if new is None else new


def commits_in_session(conn, iid, sid):
    """그 회차에 기록된 커밋. 경계는 〔이 회차 created ~ 다음 회차 created〕다.

    회차보다 **먼저** 기록된 커밋은 어느 회차에도 안 든다 — 사람이 손으로 붙인
    커밋을 세션의 성과로 보여 주면 판정이 거짓이 된다."""
    row = conn.execute(
        "SELECT created FROM issue_session WHERE id=? AND issue_id=?",
        (int(sid), int(iid))).fetchone()
    if row is None:
        return []
    start = row["created"]
    nxt = conn.execute(
        "SELECT MIN(created) AS c FROM issue_session"
        " WHERE issue_id=? AND created>?", (int(iid), start)).fetchone()["c"]
    sql = ("SELECT * FROM issue_commit WHERE issue_id=? AND at>=?")
    args = [int(iid), start]
    if nxt:
        sql += " AND at<?"
        args.append(nxt)
    sql += " ORDER BY at, id"
    return [dict(r) for r in conn.execute(sql, args)]


def pending_verdicts(conn, limit=50):
    """판정을 기다리는 회차 — 새것부터. 이슈 제목을 함께 싣는다(대기함이
    이슈를 하나씩 열지 않으려고 있는 화면이다).

    `issue_task` 뷰를 조인해 조각은 원천적으로 빠진다.

    **잘린 건수는 호출부가 말한다(조용한 절단 금지)** — `undated_open_issues`
    가 세운 이 저장소의 관례를 그대로 따른다. 안 말하면 `created DESC` 정렬
    때문에 오래된 것이 영영 안 보인다(라이브 실측: 147건 대기·50건 반환·
    잘림 안내 0 — 오래된 97건은 새 50건을 다 판정하기 전엔 못 본다).
    "여러 건을 한눈에" 가 존재 이유인 화면이 대상의 3분의 2를 숨기면 안 된다."""
    return [dict(r) for r in conn.execute(
        "SELECT s.*, t.title, t.state FROM issue_session s"
        " JOIN issue_task t ON t.id=s.issue_id"
        " WHERE s.verdict='' AND s.origin='launch'"
        " ORDER BY s.created DESC LIMIT ?", (limit,))]


def pending_verdicts_count(conn):
    """상한이 잘라 낸 뒤에도 "몇 건이 남았나"를 말하려면 전체 수가 필요하다
    (`undated_open_count` 와 같은 계약·같은 이유)."""
    return conn.execute(
        "SELECT COUNT(*) FROM issue_session s"
        " JOIN issue_task t ON t.id=s.issue_id"
        " WHERE s.verdict='' AND s.origin='launch'").fetchone()[0]


def issues_with_sessions(conn, bg_ids):
    """주어진 bg id 들 중 하나라도 물고 있는 이슈 id → 그 이슈의 bg id 목록.

    목록 화면이 "이 이슈에 세션이 돌고 있다"를 표시하려고 쓴다(이슈 #25 5항).
    빈 입력이면 DB 를 안 친다 — `IN ()` 은 SQL 문법 오류다."""
    ids = [i for i in dict.fromkeys(bg_ids) if i]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    out = {}
    for r in conn.execute(
            f"SELECT issue_id, bg_id FROM issue_session WHERE bg_id IN ({marks})",
            ids):
        out.setdefault(r["issue_id"], []).append(r["bg_id"])
    return out


def closed_bg_ids(conn, bg_ids):
    """주어진 bg id 중 **닫힌 이슈에만** 걸린 것의 집합(이슈 #20158).

    `issue_session` 에 한 줄이라도 있고 그 줄들의 이슈가 모두 `done` 인 id 다. 열린 이슈에 하나라도 걸려
    있으면(같은 세션을 두 이슈에 붙인 경우) 빠진다 — 그 세션은 아직 일하는 이슈의 몫이다. 어느 이슈에도 안 걸린
    id 도 빠진다 — 이슈 연결이 없으면 '닫힌 이슈의 지난 회차' 라는 근거가 없다.

    일반 대화에 걸린 줄은 열린 일로 센다(`issue_live`) — 대화 세션이 커밋으로 물었던 이슈가 닫혔다고 대화까지 끄면 안 된다
    (이슈 #20544). 조각은 그 뷰가 뺀다 — 조각에 붙은 줄도, 이슈 행이 사라진 줄(지운
    이슈)도 닫힘으로 세지 않고 판정에서 뺀다 — 모르는 것을 닫힌 것으로 접으면 남의 세션을
    끄는 쪽으로 기운다. 창(`owned_bg_ids` 의 7일)은 두지 않는다 — 닫힌 이슈의 묵은 회차가 바로 그 창 밖에서 되살아나는
    세션이고, 연결 줄 자체가 '관제소가 그 이슈에 붙인 세션' 이라는 근거다. 빈 입력이면 DB 를 안 친다."""
    ids = [i for i in dict.fromkeys(bg_ids) if i]
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    states = {}
    for r in conn.execute(
            f"SELECT s.bg_id AS bg_id, i.state AS state FROM issue_session s"
            f" JOIN issue_live i ON i.id=s.issue_id WHERE s.bg_id IN ({marks})", ids):
        states.setdefault(r["bg_id"], set()).add(r["state"])
    return {b for b, st in states.items() if st == {"done"}}


def add_report(conn, iid, title, nbytes, verdict="", *, commit_sha="", no_change_reason="", todos=(), at=None,
               frozen=None):
    """리포트 메타 한 행 → rid. 본문 파일은 issue_report 모듈 몫이다.
    제목이 비면 '결과 리포트' — 목록에서 빈 링크가 되면 누를 것이 없다.

    verdict 는 issue_report.extract_verdict 가 뽑은 판정 한 문장(이슈 #703).
    기본값을 두는 것은 다른 호출자(테스트 등)가 그대로 돌게 하기 위해서다.
    `commit_sha`·`no_change_reason` 은 요건 리포트 관문이 통과시킨 값이다(이슈 #1556, issue_report_view.handle_upload).

    `todos` 는 그 리포트의 「당신이 할 일」 [(라벨, 할 일)](이슈 #1478) — 리포트 행과 **한 트랜잭션**으로 넣는다.
    따로 커밋하면 할 일 넣기가 깨졌을 때 리포트만 남아 세션이 다시 올리고, 리포트가 두 장이 된다. 어느 쪽이 깨져도
    되돌리고 다시 던진다.

    `at` 은 리포트의 원래 시각(`add_log` 와 같은 계약, 이슈 #2294 판 B 3.3)이고 함께 넣는 할 일도 그 시각을 갖는다.
    `frozen` 은 서버 먼저가 실패한 팀 이슈 리포트의 `(op_id, body)` — 트리거가 쓴 보낼 칸 줄에 같은 커밋으로 적는다
    (이슈 #2294 판 C 3.5)."""
    clean_title = (title or "").strip() or "결과 리포트"
    at = at or _now()
    try:
        cur = conn.execute(
            "INSERT INTO issue_report(issue_id,title,bytes,created,verdict,commit_sha,no_change_reason) "
            "VALUES(?,?,?,?,?,?,?)",
            (iid, clean_title, int(nbytes), at, verdict or "", commit_sha or "", no_change_reason or ""))
        rid = cur.lastrowid
        _insert_todos(conn, iid, rid, todos, at=at)
        _event(conn, "report", iid, "", clean_title)
        _freeze(conn, "report", rid, frozen)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return rid


def _freeze(conn, entity, row_id, frozen):
    """서버 먼저가 실패한 임시 행의 보낼 칸 줄에 `(op_id, body)` 를 적는다 — 커밋은 호출자(행 넣기와 한 커밋)."""
    if frozen is not None:
        import teamsync  # 얼린 값이 있으면 합류한 길이다
        teamsync.freeze(conn, entity, row_id, frozen)


def reports_for(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_report WHERE issue_id=? ORDER BY id DESC", (iid,))]


# ------------------------------------------------- 열람 기록(이슈 #1327 결정 6·28)

def seen_get(conn, iid, user_id):
    """그 사람이 그 이슈를 마지막으로 연 시각(`YYYY-MM-DDTHH:MM:SS`) 또는 None."""
    r = conn.execute("SELECT seen_at FROM issue_seen WHERE issue_id=? AND user_id=?",
                     (int(iid), int(user_id))).fetchone()
    return r["seen_at"] if r else None


def seen_set(conn, iid, user_id, at):
    """시각을 그대로 적는다 — `at` 이 None 이면 행을 지운다(「봤음」 되돌리기가 그 전 값으로 돌린다). 그 전 값을 낸다."""
    prev = seen_get(conn, iid, user_id)
    if at is None:
        conn.execute("DELETE FROM issue_seen WHERE issue_id=? AND user_id=?", (int(iid), int(user_id)))
    else:
        conn.execute("INSERT INTO issue_seen(issue_id, user_id, seen_at) VALUES (?,?,?)"
                     " ON CONFLICT(issue_id, user_id) DO UPDATE SET seen_at=excluded.seen_at",
                     (int(iid), int(user_id), at))
    conn.commit()
    return prev


def seen_mark(conn, iid, user_id, at=None):
    """지금(또는 `at`) 열었다고 적는다 — 더 늦은 시각이 이미 있으면 그대로 둔다. 그 전 값을 낸다.

    그 전 값 뒤에 나온 리포트(`created > prev`)도, 안 닫힌 확인 요청 알림(`report_ask`)도 없으면 적지 않는다(이슈 #20060
    작업 1, #20072). 열람 시각을 읽는 곳은 안 본 리포트 판정(`created > seen`)과 머리 줄 조각 주소, 확인 요청 해소
    (`retract._report_ask`)뿐이라, 그런 것이 없으면 prev 로 세나 `at` 으로 세나 판정이 같다 — 쓰기만 빼서 열 때마다 `data_version` 이 올라 지어 둔 본문이 무효가 되는 것을 막는다. 연 적 없으면(prev
    None) 지금처럼 적는다. 「봤음」(`seen_set`)은 이 문턱을 거치지 않는다. 조수 판의 「볼 것」도 열람 시각을 읽으므로 조수·임시
    조수 이슈는 그 뒤에 새 줄이 있으면 적는다(`_secretary_news`, 이슈 #20111 판 3)."""
    at = at or _now()
    prev = seen_get(conn, iid, user_id)
    if prev is not None and prev >= at:
        return prev
    if prev is not None and conn.execute(
            "SELECT 1 FROM issue_report WHERE issue_id=? AND created>? LIMIT 1", (int(iid), prev)).fetchone() is None \
            and conn.execute("SELECT 1 FROM notification WHERE issue_id=? AND kind='report_ask' AND cleared_at IS NULL"
                             " AND at>=? LIMIT 1", (int(iid), prev)).fetchone() is None \
            and not _secretary_news(conn, iid, prev):
        return prev
    seen_set(conn, iid, user_id, at)
    return prev


def _secretary_news(conn, iid, prev):
    """조수·임시 조수 이슈(이슈 #20111 판 3)에 `prev` 뒤에 새 로그 줄이나 바뀐 대화 행이 있나 — 조수 판의 「볼 것」
    (`secretary_board`)이 열람 시각으로 걷히므로 그런 것이 있으면 적어야 한다. 임시 조수는 결과 줄이 부모(조수) 이슈에 남아
    부모의 로그도 본다. 조수가 턴 끝에 낸 답 알림(`notification`, `kind='other'`)도 본다 — 「볼 것」이 그 알림을 세므로(이슈
    #20243 판단 54) 답 알림만 온 조수도 창을 열면 적어야 수가 걷힌다. 다른 이슈는 거짓이다."""
    row = get(conn, iid)
    if row is None or not secretary_ledger.is_any(row):
        return False
    ids = [int(iid)] + ([int(row["parent_id"])] if row.get("parent_id") else [])
    marks = ",".join("?" * len(ids))
    return conn.execute(f"SELECT 1 FROM issue_log WHERE issue_id IN ({marks}) AND at>? LIMIT 1", (*ids, prev)).fetchone() \
        is not None or conn.execute("SELECT 1 FROM issue_session_chat WHERE issue_id=? AND updated>? LIMIT 1",
                                    (int(iid), prev)).fetchone() is not None \
        or conn.execute("SELECT 1 FROM notification WHERE issue_id=? AND kind='other' AND at>? LIMIT 1",
                        (int(iid), prev)).fetchone() is not None


def unseen_reports(conn, user_id, since, *, iid=None, seen_override=None):
    """「안 본 리포트」 후보 — `since` 뒤에 나온 **이슈별 최신** 리포트 가운데 그 사람이 그 뒤로 그 이슈를 연 적
    없는 것(결정 6). 새것 먼저. 행은 리포트 칸에 `title_issue`·`state` 를 더한 dict. `user_id` 가 None 이면 아무도
    연 적 없는 것으로 센다. `iid` 를 주면 그 이슈만, `seen_override` 를 주면 DB 대신 그 시각을 그 이슈의 열람
    시각으로 쓴다(상세 머리 줄 조각이 「이 쪽을 열기 전」 값으로 다시 그릴 때 — B5)."""
    args = [since]
    where = ""
    if iid is not None:
        where = " AND r.issue_id=?"
        args.append(int(iid))
    rows = [dict(r) for r in conn.execute(
        "SELECT r.*, t.title AS title_issue, t.state AS state, t.done_at AS issue_done_at FROM issue_report r"
        " JOIN issue_task t ON t.id=r.issue_id"
        " WHERE r.id IN (SELECT MAX(id) FROM issue_report GROUP BY issue_id)"
        " AND r.created>=?" + where + " ORDER BY r.created DESC, r.id DESC", args)]
    out = []
    for r in rows:
        if seen_override is not None and iid is not None:
            seen = seen_override or None
        else:
            seen = seen_get(conn, r["issue_id"], user_id) if user_id is not None else None
        if seen is None or r["created"] > seen:
            out.append(r)
    return out


def get_report(conn, iid, rid):
    """그 이슈 소속일 때만 되돌린다 — issue_id 를 조건에 함께 두는 것이 이슈
    경계를 넘는 조회(`/issues/1/report/<남의 rid>`)를 막는 자리다."""
    r = conn.execute("SELECT * FROM issue_report WHERE id=? AND issue_id=?",
                     (rid, iid)).fetchone()
    return dict(r) if r else None


def delete_report(conn, iid, rid):
    cur = conn.execute("DELETE FROM issue_report WHERE id=? AND issue_id=?",
                       (rid, iid))
    conn.commit()
    return cur.rowcount > 0


def latest_verdicts_map(conn, ids):
    """{issue_id: 그 이슈의 최신 issue_report.verdict} 일괄 조회(이슈 #703
    Task 7) — `issue_meta_map` 과 같은 계약(행 수와 무관하게 쿼리 1회).

    `issue_report.id` 는 auto-increment 라(`add_report`) 이슈별 MAX(id) 가
    곧 최신 리포트다. **그 최신 리포트의 verdict 를 그대로 낸다 — 비어
    있어도 더 옛 리포트의 non-empty verdict 로 대체하지 않는다**(최신이
    "판정 없음"이면 그게 지금 상태의 진실이다, 옛 판정으로 덮으면 거짓말).
    빈 문자열이 담기는 것은 정상이고, 호출자는 `dict.get(iid, "")` 로
    "이슈에 리포트가 아예 없음"과 "있는데 verdict 가 빈 최신 리포트"를
    같은 빈 문자열로 받는다 — 화면은 어차피 둘 다 안 그린다."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT issue_id, verdict FROM issue_report WHERE id IN ("
        f"SELECT MAX(id) FROM issue_report WHERE issue_id IN ({ph}) "
        f"GROUP BY issue_id)", ids)
    return {r["issue_id"]: r["verdict"] for r in rows}


# --------------------------------------------------- 사람에게 남은 할 일(이슈 #1478)
# 리포트 「당신이 할 일」 한 줄 = `human_todo` 한 행. 화면은 todos 모듈(/todos)이다.

def _todo_select():
    """할 일 목록 조회의 머리. 이슈 표를 뷰(`issue_task`)가 아니라 그대로 본다 — 뷰로 붙이면 조각(kind='idea')
    이슈의 할 일이 「지워진 이슈」로 그려진다. 할 일은 사람 몫이라 이슈 종류와 무관하게 선다(그물
    `test_no_new_raw_list_queries` 의 `allow` 항목이 이 함수 이름을 지목한다). 일반 대화의 할 일은 뺀다(이슈 #20544) — 대화에는
    리포트가 없고, 대화 제목이 이슈 사이에 서면 안 된다. 이슈가 된 대화의 할 일은 선다."""
    return ("SELECT h.*, t.title AS issue_title, t.state AS issue_state, t.done_at AS issue_done_at, t.body AS issue_body,"
            " r.title AS report_title, r.verdict AS report_verdict"
            " FROM human_todo h"
            " LEFT JOIN issue t ON t.id=h.issue_id"
            " LEFT JOIN issue_report r ON r.id=h.report_id"
            f" WHERE COALESCE(t.kind,'')<>'{CHAT_KIND}'")


def _insert_todos(conn, iid, rid, pairs, *, at=None):
    """`add_todos` 의 본체 — 커밋하지 않는다(`add_report` 가 리포트 행과 한 트랜잭션으로 부른다).

    같은 이슈에 같은 (라벨, 할 일)의 **안 끝낸** 행이 이미 있으면 건너뛴다 — 다시 올린 리포트나 다음 회차 리포트가
    같은 줄을 되풀이한다. 끝낸 줄이 뒤 리포트에 또 나오면 새 행이다(뒤 리포트가 아직 할 일이라고 말한다).
    `at` 은 만든 시각이고 없으면 지금이다(`add_report` 가 리포트 시각을 넘긴다)."""
    now = at or _now()
    n = 0
    for label, text in pairs or ():
        text = (text or "").strip()
        label = (label or "").strip()
        if not text:
            continue
        if conn.execute("SELECT 1 FROM human_todo WHERE issue_id=? AND label=? AND text=? AND done_at IS NULL",
                        (int(iid), label, text)).fetchone():
            continue
        conn.execute("INSERT INTO human_todo(issue_id, report_id, label, text, created)"
                     " VALUES (?,?,?,?,?)", (int(iid), int(rid), label, text, now))
        n += 1
    return n


def add_todos(conn, iid, rid, pairs):
    """[(라벨, 할 일)] → 넣은 행 수. 할 일이 빈 쌍과 이미 열린 같은 줄은 건너뛴다(`_insert_todos`)."""
    n = _insert_todos(conn, iid, rid, pairs)
    conn.commit()
    return n


def open_todos(conn):
    """안 끝낸 할 일 — 오래된 것 먼저. 행에 이슈 제목·상태·본문과 리포트 제목·판정을 붙인다(이슈나 리포트가
    지워졌으면 그 칸은 None)."""
    return [dict(r) for r in conn.execute(
        _todo_select() + " AND h.done_at IS NULL ORDER BY h.created ASC, h.id ASC")]


def done_todos(conn, limit=20):
    """최근에 끝낸 할 일 — 끝낸 시각 새것 먼저."""
    return [dict(r) for r in conn.execute(
        _todo_select() + " AND h.done_at IS NOT NULL ORDER BY h.done_at DESC, h.id DESC LIMIT ?",
        (int(limit),))]


def report_todos(conn, rid):
    """그 리포트에서 나온 안 끝낸 할 일 — 넣은 순서대로."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM human_todo WHERE report_id=? AND done_at IS NULL ORDER BY id", (int(rid),))]


def todo_done(conn, tid, user_id=None):
    """끝냈다고 적는다. 이미 끝낸 행은 그대로 둔다(멱등 — 두 번 눌러도 처음 시각이 남는다).
    이번 호출로 바뀌었으면 True."""
    cur = conn.execute("UPDATE human_todo SET done_at=?, done_by=? WHERE id=? AND done_at IS NULL",
                       (_now(), user_id, int(tid)))
    conn.commit()
    return cur.rowcount > 0


def todo_undone(conn, tid):
    """「했다」를 되돌린다 — 끝낸 행의 `done_at`·`done_by` 를 NULL 로. 안 끝낸 행·없는 행은 그대로 둔다(멱등).
    이번 호출로 바뀌었으면 True."""
    cur = conn.execute("UPDATE human_todo SET done_at=NULL, done_by=NULL WHERE id=? AND done_at IS NOT NULL",
                       (int(tid),))
    conn.commit()
    return cur.rowcount > 0


def drop_report_todos(conn, rid):
    """업로드가 되돌려질 때(issue_report.save·save_with_bundle) 그 리포트에서 막 넣은 할 일을 걷는다.
    사람이 지운 리포트에는 부르지 않는다 — 그때는 할 일이 남는다."""
    conn.execute("DELETE FROM human_todo WHERE report_id=?", (int(rid),))
    conn.commit()


def open_todo_count(conn, older_than=None):
    """안 끝낸 할 일 수(접힌 것까지) — 목록(`open_todos`)처럼 일반 대화의 것은 뺀다. `older_than`(`_now()` 꼴 시각)을 주면 그보다 먼저 생긴 것만
    센다. 사람에게 보이는 수(띠·메뉴·낮 묶음)는 접힌 것을 뺀 `todos_model.front_todos` 의 것이다(이슈 #20787)."""
    sql = ("SELECT COUNT(*) FROM human_todo h WHERE done_at IS NULL"
           f" AND {_not_chat('h.issue_id')}")
    if older_than is None:
        r = conn.execute(sql).fetchone()
    else:
        r = conn.execute(sql + " AND created<?", (older_than,)).fetchone()
    return r[0]


def open_todo_facts(conn):
    """안 끝낸 할 일의 접기 재료만 — `{id, issue_id, created, issue_state, issue_done_at}`. 메뉴 숫자가 5초마다 세므로 본문을 싣지 않는다."""
    return [dict(r) for r in conn.execute(
        "SELECT h.id, h.issue_id, h.created, t.state AS issue_state, t.done_at AS issue_done_at"
        " FROM human_todo h LEFT JOIN issue t ON t.id=h.issue_id"
        f" WHERE COALESCE(t.kind,'')<>'{CHAT_KIND}' AND h.done_at IS NULL")]


# --------------------------------------------------- 첨부 파일(이슈 #70 4항)
# issue_report 4함수의 미러 — 메타는 여기(DB), 본문 파일은 issue_file 모듈.

def add_file(conn, iid, name, nbytes, note="", *, at=None, frozen=None):
    """첨부 메타 한 행 → fid. 이름이 비면 'file' — 원본 파일명이 이름의
    정본이라(저장 파일명은 fid 뿐) 빈 이름은 내려받기 자체를 망가뜨린다.
    `at` 은 첨부의 원래 시각(`add_log` 와 같은 계약, 이슈 #2294 판 B 3.3)이다. `frozen` 은 `add_report` 의 같은 인자."""
    clean = (name or "").strip() or "file"
    cur = conn.execute(
        "INSERT INTO issue_file(issue_id,name,bytes,created,note)"
        " VALUES(?,?,?,?,?)",
        (iid, clean, int(nbytes), at or _now(), note_clean(note)))
    _freeze(conn, "file", cur.lastrowid, frozen)
    conn.commit()
    return cur.lastrowid


# 첨부 설명 상한(이슈 #1288) — 목록의 한 줄 이름 자리라 문단이 아니다.
FILE_NOTE_MAX = 200


def note_clean(note):
    """첨부 설명 정리 — 줄바꿈·연속 공백을 한 칸으로 접고 상한에서 자른다.
    화면 행 이름과 발사 프롬프트의 `- 설명 — 이름` 한 줄에 그대로 들어가는
    값이라, 줄바꿈이 남으면 프롬프트의 목록 줄이 둘로 갈라진다."""
    return " ".join(str(note or "").split())[:FILE_NOTE_MAX]


def set_file_note(conn, iid, fid, note):
    """그 이슈 소속 첨부의 설명을 바꾼다 → 바뀐 행이 있나. 빈 값은 설명 지우기."""
    cur = conn.execute("UPDATE issue_file SET note=? WHERE id=? AND issue_id=?",
                       (note_clean(note), fid, iid))
    conn.commit()
    return cur.rowcount > 0


def files_for(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_file WHERE issue_id=? ORDER BY id DESC", (iid,))]


def get_file(conn, iid, fid):
    """그 이슈 소속일 때만 — get_report 와 같은 경계(남의 fid 조회 차단)."""
    r = conn.execute("SELECT * FROM issue_file WHERE id=? AND issue_id=?",
                     (fid, iid)).fetchone()
    return dict(r) if r else None


def files_present(conn, pairs):
    """[(이슈 id, 첨부 id)…] 중 첨부가 그 이슈 소속으로 남아 있는 쌍의 모음 — `get_file` 과 같은 경계를 여러 장 한 번에 잰다
    (이슈 #2403 판 3: 기록의 답 그림 줄이 그림마다 따로 묻던 것). 첨부 id 로 한 번 묻고(많으면 500개씩) 이슈 소속은 여기서 맞춘다."""
    want = {(int(i), int(f)) for i, f in pairs}
    fids = sorted({f for _i, f in want})
    have = set()
    for k in range(0, len(fids), 500):
        part = fids[k:k + 500]
        have.update((int(r["issue_id"]), int(r["id"])) for r in conn.execute(
            f"SELECT id, issue_id FROM issue_file WHERE id IN ({','.join('?' * len(part))})", part))
    return have & want


def delete_file(conn, iid, fid):
    cur = conn.execute("DELETE FROM issue_file WHERE id=? AND issue_id=?",
                       (fid, iid))
    conn.commit()
    return cur.rowcount > 0


# ----------------------------------------------- 이슈 화면 세션 대화(이슈 #769)

# 보내기 전 글(이슈 #20289) — 임시저장(`kept`)·예약(`sched`) 행은 사람이 아직 안 보낸 글이고, `hold`(이슈 #20705)는 보내기를 눌렀지만
# 관제소가 아직 들고 있는 글, `stt`(이슈 #20346)는 받아쓰는 중이거나 보내기를 기다리는 음성 메시지다. 이 표를 「보낸 글」로 읽는 곳은 넷 다
# 뺀다(`CHAT_NOT_PRE`). 임시저장·예약 화면의 목록·조작은 앞의 둘만 본다(`CHAT_DRAFT`). 상태들을 글자로 다시 적지 않는다(그물
# `tests/test_chat_states.py`).
CHAT_PRE_STATES = ("kept", "sched", "hold", "stt")
CHAT_PRE = "state IN ('kept','sched','hold','stt')"
# 실패한 받아쓰기(글이 빈 음성 행)도 보낸 글이 아니다 — 글이 있는 실패는 보내기 실패라 보통 글처럼 읽고, 기존 「다시 보내기」가 맡는다
_STT_FAILED = "state='failed' AND voice_dur>0 AND text=''"
# 앞뒤에 AND·OR 가 붙어도 뜻이 안 바뀌게 괄호로 묶는다
CHAT_NOT_PRE = f"(state NOT IN ('kept','sched','hold','stt') AND NOT ({_STT_FAILED}))"
# 내가 쓴 글로 읽는 곳(내 글 목록·찾기·마지막 글)은 취소한 글(`withdrawn` — 옮긴 글도 든다)과 빼라는 글(`via='drop'`, 이슈 #20705)도
# 뺀다 — 새 세션으로 넘기느라 받아 둔 동안은 `via` 가 `relay` 라 `reason` 이 표지를 든다(`repark_chat`)
CHAT_MINE = f"{CHAT_NOT_PRE} AND state<>'withdrawn' AND via<>'drop' AND NOT (via='relay' AND reason='drop')"
CHAT_DRAFT_STATES = ("kept", "sched")
CHAT_DRAFT = "state IN ('kept','sched')"
STT_DROP = "drop"       # `stt` 행의 `reason` — 지움 대기. 받아쓰기는 끝까지 가되 보내지도 임시저장으로 바꾸지도 않는다


def add_session_chat(conn, iid, sid, mid, mode, text, fids, state="sent", *, reason="", resend_of=None, once="",
                     due="", via="", voice_dur=0, stt_then=""):
    """보낸 글 한 행 → id. fids 는 이 글과 함께 저장한 이슈 첨부 번호들이다. state 는 전달 상태
    (이슈 #2112 — 판 1 은 항상 sent, 판 2 가 다른 값을 넣는다), updated 는 처음엔 created 와 같다. `reason` 은 처음부터
    failed 로 쓰는 행의 까닭, `resend_of` 는 다시 보내기가 가리키는 옛 행 id 다(설계 5.8). `once` 는 보내기 한 번의 열쇠(이슈
    #20111 판 3·#20705) — 같은 이슈에 같은 값이 이미 있으면 `sqlite3.IntegrityError` 가 오른다(행은 안 생긴다). `due`·`via` 는 보내기 전
    글(이슈 #20289)의 보낼 시각과 예약대로 보낸 표지, `voice_dur`·`stt_then` 은 음성 메시지(이슈 #20346)의 길이(초)와 받아쓴 뒤
    할 일(send·edit)이다. 다시 보내는 행(`resend_of`)은 옛 행의 음성 칸을 잇는다 — 보내는 길이 여럿이라 여기 한 곳에서 한다."""
    now = _now()
    if resend_of is not None and not voice_dur:
        old = conn.execute("SELECT voice_dur, stt_then FROM issue_session_chat WHERE id=?", (int(resend_of),)).fetchone()
        voice_dur, stt_then = tuple(old) if old else (0, "")
    try:
        cur = conn.execute(
            "INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,fids,created,state,updated,reason,resend_of,once,"
            "due,via,voice_dur,stt_then) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (int(iid), sid, mid, mode, text or "",
             ",".join(str(int(f)) for f in fids), now, state, now, reason or "",
             None if resend_of is None else int(resend_of), once or "", due or "", via or "",
             int(voice_dur or 0), stt_then or ""))
        # 보관한 대화에 글을 보내면 목록으로 돌아온다(이슈 #20544). 임시저장과, 받아써서 임시저장할 음성(`edit`)은 아직 보낸 글이 아니다
        if state != "kept" and not (state == "stt" and stt_then == "edit"):
            conn.execute("UPDATE plain_chat SET archived_at='' WHERE issue_id=? AND archived_at<>''", (int(iid),))
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise
    conn.commit()
    return cur.lastrowid


def talk_ids(conn, iid):
    """이 이슈와 같은 대화인 번호들 — 자기 번호가 처음이다. 팀으로 올리면 번호만 바뀌고 세션은 그대로라(이슈 #20544), 올리기 전 번호와 새 번호의
    대화는 하나다. 대응표는 이 PC 에만 있다. 팀 콘솔로 옮긴 옛 안내 행은 번호가 같아 걸리지 않는다."""
    iid = int(iid)
    if not _has_table(conn, "migrate_map"):
        return [iid]
    rows = conn.execute("SELECT new_id FROM migrate_map WHERE kind='seal' AND old_id=? AND new_id<>old_id"
                        " UNION SELECT old_id FROM migrate_map WHERE kind='seal' AND new_id=? AND new_id<>old_id", (iid, iid))
    return [iid, *sorted(int(r[0]) for r in rows if r[0] is not None)]


def talk_file_home(conn, iid, fid):
    """첨부 주소의 번호 → 그 파일이 사는 번호. `iid` 것이 아니고 같은 대화의 다른 번호(`talk_ids` — 팀으로 올리기 전후) 것이면 그 번호,
    그 밖은 `iid` 그대로다(남의 이슈 파일은 여전히 없는 파일이다)."""
    if get_file(conn, iid, fid) is None:
        for n in talk_ids(conn, iid)[1:]:
            if get_file(conn, n, fid) is not None:
                return n
    return iid


def talk_chats(conn, iid, sid=None):
    """그 대화에 보낸 글 — `session_chats` 와 같되 올리기 전후 번호(`talk_ids`)의 글을 함께 준다. 화면이 읽기만 할 때 쓴다. 행의 `issue_id` 가
    그 글과 첨부가 사는 번호다."""
    ids = talk_ids(conn, iid)
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM issue_session_chat WHERE issue_id IN ({','.join('?' * len(ids))}) AND {CHAT_NOT_PRE}"
        + (" AND sid=?" if sid is not None else "") + " ORDER BY id", (*ids, *([sid] if sid is not None else [])))]


def session_chats(conn, iid, sid, limit=None):
    """그 이슈·세션에 보낸 글(보내기 전 글 `CHAT_PRE_STATES` 는 뺀다) — 오래된 것부터. `limit` 이 정수면 최근 그만큼만, None 이면 모두."""
    if limit is None:
        rows = conn.execute(
            f"SELECT * FROM issue_session_chat WHERE issue_id=? AND sid=? AND {CHAT_NOT_PRE}"
            " ORDER BY id", (int(iid), sid)).fetchall()
        return [dict(r) for r in rows]
    rows = conn.execute(
        f"SELECT * FROM issue_session_chat WHERE issue_id=? AND sid=? AND {CHAT_NOT_PRE}"
        " ORDER BY id DESC LIMIT ?", (int(iid), sid, int(limit))).fetchall()
    return [dict(r) for r in reversed(rows)]


def session_chat_resent(conn, iid, cid, *, dead=False):
    """그 글을 이미 다시 보냈나(이슈 #20110) → 다시 보낸 행의 번호(새것), 아니면 0. 같은 첫 글에서 갈라진 다시 보내기 사슬(`resend_of`)에 이 행보다 뒤에 선 행이 있고 그
    행이 `failed`·`withdrawn` 이 아니면 다시 보낸 것이다. 이슈 전체에서 본다: 인계 중이면 새 행은 새 세대 sid 로 선다. `dead` 면 다시
    보냈다가 못 갔거나 거둔 행도 센다(다시 보내기가 어떻게 됐는지 묻는 답)."""
    rows = conn.execute("SELECT id, resend_of, state FROM issue_session_chat WHERE issue_id=? AND resend_of IS NOT NULL",
                        (int(iid),)).fetchall()
    of = {r[0]: r[1] for r in rows}

    def first(i):
        while of.get(i) is not None:
            i = of[i]
        return i
    return max((i for i, _of, state in rows if i > cid and (dead or state not in ("failed", "withdrawn")) and first(i) == first(cid)),
               default=0)


def clear_session_chat_once(conn, cid):
    """맡기기 열쇠를 비운다 → 바뀐 행 수(이슈 #20705) — 취소한 글과 못 간 글은 아무 데도 안 갔으니 사람이 같은 열쇠로 다시
    보낼 수 있어야 한다."""
    cur = conn.execute("UPDATE issue_session_chat SET once='' WHERE id=? AND once<>''", (int(cid),))
    conn.commit()
    return cur.rowcount


def set_session_chat_once(conn, cid, once):
    """빈 맡기기 열쇠 칸에 `once` 를 적는다 → 바뀐 행 수(이슈 #20111 판 3 — 임시 조수를 고른 글이 조수에게 바로 간 때). 같은 이슈에
    이미 그 열쇠가 있으면 0 이다(먼저 선 행이 답한다)."""
    try:
        cur = conn.execute("UPDATE issue_session_chat SET once=? WHERE id=? AND once=''", (once, int(cid)))
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        return 0
    conn.commit()
    return cur.rowcount


def set_session_chat_state(conn, cid, state, *, reason=None, only_from=None, mode=None, child_id=None, via=None, sid=None,
                           due=None, only_waiting=False):
    """보낸 글 한 행의 전달 상태를 바꾼다 → 바뀐 행 수(이슈 #2112 F11). `issue_session_chat` 의 상태 전이는 모두 이 길로
    — `updated` 를 늘 쓴다(조각 도장이 이 칸과 상태 요약으로 바뀜을 잰다). `reason`·`mode` 가 None 이면 그 칸은 그대로,
    `only_from` 이면 지금 상태가 그 값일 때만 바꾼다(경합에서 늦은 쪽이 0 을 받는다). `mode` 는 받아 둔 행이 넘기기 일을
    놓쳐 보통 길(깨우기)로 갈 때만 쓴다(`sessionchat.send`). `child_id` 는 임시 조수에게 준 글의 자식 이슈 번호다(이슈 #20111 판 3,
    `tempsec.give`). `via`·`sid` 는 예약 발송(이슈 #20289)이 실패를 적을 때 그 표지와 고른 받는 세션을 남긴다. `only_waiting` 이면
    띄우기를 기다리는 임시 조수 글(`due` 가 있고 자식이 없다)일 때만 바꾼다(이슈 #20705) — 띄우기로 잡는 쪽(`due=""`)과 취소가 이
    한 문장을 겨룬다.
    글이 안 가게 됐으면(`failed`·`withdrawn`) 그 글을 가리키던 앞 글의 「아래 글로 바꿨다」·「빼라고 보냈다」를 여기서 되돌린다(이슈 #20705) —
    끄기, 거두기, 넘기다 난 실패가 모두 이 길로 온다."""
    sets, args = ["state=?", "updated=?"], [state, _now()]
    if reason is not None:
        sets.append("reason=?")
        args.append(reason)
    if mode is not None:
        sets.append("mode=?")
        args.append(mode)
    if child_id is not None:
        sets.append("child_id=?")
        args.append(int(child_id))
    if via is not None:
        sets.append("via=?")
        args.append(via)
    if sid is not None:
        sets.append("sid=?")
        args.append(sid)
    if due is not None:
        sets.append("due=?")
        args.append(due)
    sql = f"UPDATE issue_session_chat SET {', '.join(sets)} WHERE id=?"
    args.append(int(cid))
    if only_from is not None:
        sql += " AND state=?"
        args.append(only_from)
    if only_waiting:
        sql += " AND due<>'' AND child_id IS NULL"
    cur = conn.execute(sql, args)
    conn.commit()
    if cur.rowcount and state in ("failed", "withdrawn"):
        try:
            import sentact         # 늦은 import — sentact 가 이 모듈을 싣는다
            sentact.lost(conn, int(cid))
        except Exception as e:  # noqa: BLE001 — 상태는 이미 바뀌었다
            if conn.in_transaction:
                conn.rollback()
            print(f"[chat] {cid} 앞 글을 못 되돌렸다 — {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return cur.rowcount


def set_session_chat_fate(conn, cid, fate, row=None, *, only_from=None, only_row=None):
    """그 글이 뒤에 어떻게 됐나를 적는다 → 바뀐 행 수(이슈 #20705). `fate` 는 빈 값·`stop`·`drop`·`swap`·`move`, `row` 는 대신한
    글이나 옮겨 간 글, 빼라는 글의 행 번호다. `updated` 는 안 쓴다 — 전달 시각으로 읽힌다(알림의 답 갈래, 조수의 새 말과 작업 중 꼬리
    글, 받은 시각). 화면 도장은 `fate`·`fate_row` 를 따로 본다(`sessionchat.links_stamp`). `only_from`·`only_row` 면 지금 `fate`·`fate_row`
    가 그 값일 때만이다."""
    only = [(col, v) for col, v in (("fate", only_from), ("fate_row", only_row)) if v is not None]
    cur = conn.execute("UPDATE issue_session_chat SET fate=?, fate_row=? WHERE id=?" + "".join(f" AND {c}=?" for c, _v in only),
                       (fate, None if row is None else int(row), int(cid), *(v for _c, v in only)))
    conn.commit()
    return cur.rowcount


def hold_chats(conn, iid=None, sid=None):
    """관제소가 들고 있는 글(`state='hold'`, 이슈 #20705) — 이슈 번호·id 차례. `iid` 를 주면 그 이슈 것만, `sid` 도 주면 그 세션에 갈 것만."""
    where, args = ("", ()) if iid is None else (" AND issue_id=?", (int(iid),))
    if sid is not None:
        where, args = where + " AND sid=?", (*args, sid)
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM issue_session_chat WHERE state='hold'{where} ORDER BY issue_id, id", args)]


def session_chat_row(conn, iid, cid):
    """그 이슈의 글 한 행 → dict, 없거나 남의 이슈 행이면 None(이슈 #20289)."""
    r = conn.execute("SELECT * FROM issue_session_chat WHERE id=? AND issue_id=?", (int(cid), int(iid))).fetchone()
    return dict(r) if r else None


def pre_chats(conn, iid):
    """그 이슈의 보내기 전 글(이슈 #20289) — 예약(`sched`)을 보낼 시각 차례로 먼저, 임시저장(`kept`)을 id 차례로 뒤."""
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM issue_session_chat WHERE issue_id=? AND {CHAT_DRAFT} ORDER BY state='kept', due, id",
        (int(iid),))]


def pre_count(conn, iid):
    """그 이슈의 보내기 전 글 수 — 상한(`chatsched.CAP`)이 센다. 받아쓰는 중인 음성(`stt`)도 든다. 몇 초 들고 있는 글(`hold`)은 안 센다."""
    return int(conn.execute(f"SELECT COUNT(*) FROM issue_session_chat WHERE issue_id=? AND ({CHAT_DRAFT} OR state='stt')",
                            (int(iid),)).fetchone()[0])


def set_session_chat_pre(conn, cid, iid, *, state, due, reason, only_from, only_due):
    """보내기 전 행의 때를 바꾼다(임시저장 ↔ 예약, 예약 시각, 한도로 미룸) → 바뀐 행 수. 지금 상태가 `only_from` 이고 `due` 가
    `only_due` 이며 보내기 전 행일 때만 — 일이 먼저 보냈거나 다른 기기가 먼저 바꿨으면 0 이다. `updated` 를 쓴다."""
    cur = conn.execute(
        "UPDATE issue_session_chat SET state=?, due=?, reason=?, updated=? WHERE id=? AND issue_id=? AND state=? AND due=?"
        f" AND {CHAT_DRAFT}", (state, due, reason, _now(), int(cid), int(iid), only_from, only_due))
    conn.commit()
    return cur.rowcount


def claim_session_chat(conn, cid, *, state, mode, sid, via, only_from, only_due):
    """보내기 전 행(`CHAT_PRE_STATES` — 들고 있는 `hold` 포함)을 보내는 행으로 바꾼다(`sent`·`waking`, 깨우는 중인 세션의 일 줄이면 `held`) → 바뀐 행 수(이슈 #20289 설계 3.2). 한 문장이라 일 둘·사람 「지금
    보내기」가 겨뤄도 하나만 1 을 받는다(`set_session_chat_state` 의 `only_from` 과 같은 꼴). `due` 가 `only_due` 일 때만 — 그새 사람이
    시각을 바꿨으면 0 이다. `created`·`updated` 를 지금으로(흐름의 자리가 보낸 때다), `reason` 은 비우고 `sid` 는 받는 세션으로,
    `via` 를 남긴다. `due` 는 그대로 둔다(흐름이 「09:00 예약 발송」의 시각으로 읽는다). 받아쓴 음성 행(`stt`)도 여기서 잡는다 —
    지움 대기(`STT_DROP`)면 0 이다."""
    now = _now()
    cur = conn.execute(
        "UPDATE issue_session_chat SET state=?, mode=?, sid=?, via=?, reason='', created=?, updated=?"
        f" WHERE id=? AND state=? AND due=? AND {CHAT_PRE} AND NOT (state='stt' AND reason=?)",
        (state, mode, sid, via, now, now, int(cid), only_from, only_due, STT_DROP))
    conn.commit()
    return cur.rowcount


def hold_to_sched(conn, cid, *, due, reason):
    """들고 있던 글(`hold`)을 예약 행으로 바꾼다(계정 한도, 이슈 #20705) → 바뀐 행 수. 그새 취소했으면 0 이다."""
    cur = conn.execute("UPDATE issue_session_chat SET state='sched', due=?, reason=?, updated=? WHERE id=? AND state='hold'",
                       (due, reason, _now(), int(cid)))
    conn.commit()
    return cur.rowcount


def unclaim_session_chat(conn, cid, row, *, only_from):
    """`claim_session_chat` 되돌리기 → 바뀐 행 수(이슈 #20289 리뷰 M2). 잡기 전 행 `row` 의 `state`·`reason`·`sid`(사람 바람 — 빈
    값일 수 있다)·`mode`·`via`·`created` 를 그대로 되쓴다. 지금 상태가 `only_from` 일 때만 — 그새 다른 길이 바꿨으면 0 이다."""
    cur = conn.execute(
        "UPDATE issue_session_chat SET state=?, reason=?, sid=?, mode=?, via=?, created=?, updated=? WHERE id=? AND state=?",
        (row["state"], row["reason"] or "", row["sid"] or "", row["mode"], row["via"] or "", row["created"], _now(),
         int(cid), only_from))
    conn.commit()
    return cur.rowcount


def delete_pre_chat(conn, iid, cid):
    """보내기 전 행, 예약대로 못 보낸 행(`failed`·`via='sched'`), 실패한 받아쓰기, 받는 세션을 못 골라 못 간 음성(`_STT_UNSENT`)을
    지운다 → 지운 행 수. 첨부와 소리는 부른 쪽이 거둔다."""
    cur = conn.execute(
        "DELETE FROM issue_session_chat WHERE id=? AND issue_id=?"
        f" AND ({CHAT_DRAFT} OR state='stt' OR (state='failed' AND via='sched') OR ({_STT_FAILED}) OR ({_STT_UNSENT}))",
        (int(cid), int(iid)))
    conn.commit()
    return cur.rowcount


# --------------------------------------------------- 음성 메시지 받아쓰기(이슈 #20346)

# 받아썼지만 받는 세션을 고르기 전에 실패한 행 — 어느 세션에도 넘긴 적이 없다. 세션을 고른 뒤의 실패는 `sid` 가 차 있고(들어갔는지
# 모르는 것도 여기다) 기존 「다시 보내기」가 기록을 보고 가른다. 둘이 겹치지 않아 한 글이 두 길로 가지 않는다
_STT_UNSENT = "state='failed' AND voice_dur>0 AND text<>'' AND stt_then='send' AND sid='' AND via=''"


def stt_failed(row):
    """실패한 받아쓰기 행인가 — `_STT_FAILED` 와 같은 잣대."""
    return bool(row["state"] == "failed" and row["voice_dur"] and not row["text"])


def stt_unsent(row):
    """받아썼지만 어느 세션에도 넘긴 적 없는 실패인가 — `_STT_UNSENT` 와 같은 잣대."""
    return bool(row["state"] == "failed" and row["voice_dur"] and row["text"] and row["stt_then"] == "send"
                and not row["sid"] and not row["via"])


def _stt_update(conn, sets, args, where, where_args):
    """음성 행 상태 바꾸기 한 문장 → 바뀐 행 수. `updated` 를 늘 쓴다. 조건이 한 문장 안에 있어 겨루면 늦은 쪽이 0 을 받는다."""
    cur = conn.execute(f"UPDATE issue_session_chat SET {sets}, updated=? WHERE {where}", (*args, _now(), *where_args))
    conn.commit()
    return cur.rowcount


def stt_done(conn, cid, text, ratio):
    """받아쓴 글과 배율을 적는다 — 아직 글이 없는 `stt` 행에만. 상태와 `reason`(지움 대기)은 그대로다. 지움 대기 행이면 `updated` 도
    그대로 둔다 — 지우는 일이 그 도장으로 자기 몫을 가린다(`stt_purge`)."""
    cur = conn.execute("UPDATE issue_session_chat SET text=?, stt_ratio=?, updated=CASE WHEN reason=? THEN updated ELSE ? END"
                       " WHERE id=? AND state='stt' AND text=''", (text, ratio, STT_DROP, _now(), int(cid)))
    conn.commit()
    return cur.rowcount


def stt_to_kept(conn, cid):
    """받아쓴 음성 행을 임시저장으로(`then=edit`) — 글이 있고 지움 대기가 아닐 때만. `created` 도 지금이다."""
    return _stt_update(conn, "state='kept', reason='', created=?", (_now(),),
                       "id=? AND state='stt' AND text<>'' AND reason<>?", (int(cid), STT_DROP))


def stt_want_edit(conn, iid, cid):
    """받아쓰는 중에 누른 「고치기」(이슈 #20347) — 아직 글이 없고 지움 대기가 아닌 `stt` 행의 할 일을 `edit` 로. 글이 선 뒤에는 0 이다.
    `updated` 는 안 건드린다 — 화면이 늦어짐을 재는 때이고 상태가 바뀐 것이 아니다(도장은 `sessionchat.links_stamp` 가 `stt_then` 을 본다)."""
    cur = conn.execute("UPDATE issue_session_chat SET stt_then='edit' WHERE id=? AND issue_id=? AND state='stt' AND text='' AND reason=''",
                       (int(cid), int(iid)))
    conn.commit()
    return cur.rowcount


def stt_mark_edit(conn, cid):
    """「고치기」로 임시저장이 된 행의 할 일을 `edit` 로 — 그대로 보내도 「고치지 않은 받아쓰기」 표지가 안 붙고, 두 번 누른 「고치기」가
    늦은 조작이 되지 않는다."""
    conn.execute("UPDATE issue_session_chat SET stt_then='edit' WHERE id=? AND state='kept'", (int(cid),))
    conn.commit()


def stt_to_sched(conn, cid, due, reason):
    """받아쓴 음성 행의 보내기를 `due` 로 미룬다(한도) — `stt_to_kept` 와 같은 조건."""
    return _stt_update(conn, "state='sched', due=?, reason=?", (due, reason),
                       "id=? AND state='stt' AND text<>'' AND reason<>?", (int(cid), STT_DROP))


def stt_fail(conn, cid, why, *, sid=None):
    """음성 행을 실패로 — 지움 대기 행은 두고 0(되돌리면 다시 받아쓴다). `sid` 를 주면 고른 받는 세션을 남긴다."""
    sets, args = "state='failed', reason=?", [why]
    if sid is not None:
        sets += ", sid=?"
        args.append(sid)
    return _stt_update(conn, sets, args, "id=? AND state='stt' AND reason<>?", (int(cid), STT_DROP))


def stt_again(conn, iid, cid):
    """실패한 받아쓰기를 다시 `stt` 로. `created` 도 지금이다 — 보내기를 기다리는 시한을 다시 센다."""
    return _stt_update(conn, "state='stt', reason='', created=?", (_now(),), f"id=? AND issue_id=? AND {_STT_FAILED}",
                       (int(cid), int(iid)))


def stt_resend(conn, iid, cid):
    """받아썼지만 어느 세션에도 못 넘긴 행(`_STT_UNSENT`)을 다시 보내기 기다림(`stt`, 글은 그대로)으로."""
    return _stt_update(conn, "state='stt', reason='', created=?", (_now(),), f"id=? AND issue_id=? AND {_STT_UNSENT}",
                       (int(cid), int(iid)))


def stt_purge(conn, cid, stamp):
    """지움 대기 행을 지운다 → 지운 행 수. 표지를 단 때(`updated`)가 `stamp` 일 때만 — 되돌렸다 다시 지운 행을 옛 일이 먼저 지우지
    않는다."""
    cur = conn.execute("DELETE FROM issue_session_chat WHERE id=? AND state='stt' AND reason=? AND updated=?",
                       (int(cid), STT_DROP, stamp))
    conn.commit()
    return cur.rowcount


def stt_drop(conn, iid, cid):
    """`stt` 행에 지움 대기를 단다."""
    return _stt_update(conn, "reason=?", (STT_DROP,), "id=? AND issue_id=? AND state='stt' AND reason=''",
                       (int(cid), int(iid)))


def stt_undrop(conn, iid, cid):
    """지움 대기를 걷는다."""
    return _stt_update(conn, "reason=''", (), "id=? AND issue_id=? AND state='stt' AND reason=?",
                       (int(cid), int(iid), STT_DROP))


def stt_move(conn, cid, new):
    """음성 행을 팀으로 올린 새 번호로 옮긴다 — 아직 안 간 행(`stt`, 못 받아쓴 것, 어느 세션에도 못 넘긴 것)만. `updated` 는 그대로다
    (지움 대기의 도장이다)."""
    cur = conn.execute("UPDATE issue_session_chat SET issue_id=? WHERE id=?"
                       f" AND (state='stt' OR ({_STT_FAILED}) OR ({_STT_UNSENT}))", (int(new), int(cid)))
    conn.commit()
    return cur.rowcount


def stt_rows(conn):
    """모든 `stt` 행(지움 대기 포함), id 차례."""
    return [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE state='stt' ORDER BY id")]


def stt_ratios(conn, n=20):
    """최근에 잰 받아쓰기 배율 `n` 개(id 내림차순) — 예상 시간이 중앙값을 쓴다."""
    return [r[0] for r in conn.execute(
        "SELECT stt_ratio FROM issue_session_chat WHERE stt_ratio>0 ORDER BY id DESC LIMIT ?", (int(n),))]


# ------------------------------------------- 멈춤·끄기 요청 기록(이슈 #2112 설계 5.7)

def add_session_ctl(conn, iid, sid, kind, turn_prompt_id="", detail=""):
    """멈춤·끄기 요청 한 행(state asked) → id. created 와 updated 는 같은 `_now()`."""
    now = _now()
    cur = conn.execute(
        "INSERT INTO session_ctl(issue_id,sid,kind,turn_prompt_id,created,state,detail,updated)"
        " VALUES(?,?,?,?,?,'asked',?,?)", (int(iid), sid, kind, turn_prompt_id or "", now, detail or "", now))
    conn.commit()
    return cur.lastrowid


def set_session_ctl(conn, rid, state, *, detail=None, only_from=None):
    """요청 행 상태를 바꾼다 → 바뀐 행 수. `detail` 이 None 이면 그 칸은 그대로, `only_from` 이면 그 상태일 때만."""
    sets, args = ["state=?", "updated=?"], [state, _now()]
    if detail is not None:
        sets.append("detail=?")
        args.append(detail)
    sql = f"UPDATE session_ctl SET {', '.join(sets)} WHERE id=?"
    args.append(int(rid))
    if only_from is not None:
        sql += " AND state=?"
        args.append(only_from)
    cur = conn.execute(sql, args)
    conn.commit()
    return cur.rowcount


def drop_session_ctl(conn, rid):
    """걸지 않은 것으로 밝혀진 요청 행을 지운다."""
    conn.execute("DELETE FROM session_ctl WHERE id=? AND state='asked'", (int(rid),))
    conn.commit()


def session_ctls(conn, sid):
    """그 세션의 멈춤·끄기 요청 — id 순."""
    return [dict(r) for r in conn.execute("SELECT * FROM session_ctl WHERE sid=? ORDER BY id", (sid,)).fetchall()]


# ------------------------------------------- 새 세션으로 넘어가기(이슈 #20300)
# 이슈 단위 행 하나(`kind='relay'`, `sid=''`)가 넘기는 중 표식이자 단계 기록이다. 표식은 마지막 relay 행이 `RELAY_ACTIVE`
# 가운데 하나이고 `updated` 가 `RELAY_STALE_SEC` 안일 때다 — 처리 스레드가 죽어 행이 멈추면 300초 뒤 가드가 무시한다.
RELAY_CTL = "relay"
RELAY_ACTIVE = ("asked", "stopping", "killing", "launching")
RELAY_STALE_SEC = 300


def _relay_dict(r):
    d = dict(r)
    try:
        d["d"] = json.loads(d.get("detail") or "{}")
    except ValueError:
        d["d"] = {}
    if not isinstance(d["d"], dict):
        d["d"] = {}
    return d


def _relay_fresh(row, now=None):
    """활성 상태이고 `updated` 가 `RELAY_STALE_SEC` 안인가 — 시각은 `_now()` 꼴(로컬)."""
    if row is None or row["state"] not in RELAY_ACTIVE:
        return False
    try:
        t0 = _dt.datetime.fromisoformat(str(row["updated"])[:19])
        t1 = _dt.datetime.fromisoformat(str(now or _now())[:19])
    except ValueError:
        return False
    return (t1 - t0).total_seconds() <= RELAY_STALE_SEC


def _relay_last(conn, iid):
    return conn.execute("SELECT * FROM session_ctl WHERE issue_id=? AND kind=? AND sid='' ORDER BY id DESC LIMIT 1",
                        (int(iid), RELAY_CTL)).fetchone()


def relay_begin(conn, iid, detail):
    """넘기는 중 표식을 세운다 → 새 행 id, 이미 낡지 않은 표식이 서 있으면 None. `BEGIN IMMEDIATE` 한 트랜잭션이라 두 기기가
    거의 같이 눌러도 하나만 받아들인다."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _relay_fresh(_relay_last(conn, iid)):
            conn.rollback()
            return None
        now = _now()
        cur = conn.execute(
            "INSERT INTO session_ctl(issue_id,sid,kind,turn_prompt_id,created,state,detail,updated)"
            " VALUES(?,'',?,'',?,'asked',?,?)",
            (int(iid), RELAY_CTL, now, json.dumps(detail or {}, ensure_ascii=False), now))
        conn.commit()
        return cur.lastrowid
    except BaseException:
        conn.rollback()
        raise


def relay_row(conn, iid):
    """그 이슈의 마지막 relay 행(`d` = detail 을 푼 dict) — 없으면 None."""
    r = _relay_last(conn, iid)
    return _relay_dict(r) if r is not None else None


def relay_active(conn, iid, now=None):
    """서 있는 넘기는 중 표식 — `relay_row` 가 활성이고 낡지 않았을 때만, 아니면 None."""
    r = relay_row(conn, iid)
    return r if _relay_fresh(r, now) else None


def relay_by_id(conn, rid):
    """relay 행 하나(`d` 포함) — 없으면 None."""
    r = conn.execute("SELECT * FROM session_ctl WHERE id=? AND kind=?", (int(rid), RELAY_CTL)).fetchone()
    return _relay_dict(r) if r is not None else None


def relay_set(conn, rid, state, **upd):
    """relay 행의 상태를 바꾸고 detail JSON 에 `upd` 를 합쳐 쓴다 → 바뀐 행 수. `updated` 를 늘 쓴다(표식의 나이).

    끝난 행(`done`·`failed`)은 다른 상태로 못 바꾼다(0) — 늦게 온 스레드 쓰기나 겹친 재기동 복구가 끝난 행을 활성 단계로 되돌려
    `updated` 를 새로 쓰면 300초 표식이 다시 선다. 같은 끝 상태로 detail 만 더하는 쓰기는 받는다. 읽고 합쳐 쓰기는 `BEGIN
    IMMEDIATE` 한 트랜잭션이다 — 두 쓰기가 같은 detail 을 읽고 서로의 칸을 지우지 않게."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT * FROM session_ctl WHERE id=? AND kind=?", (int(rid), RELAY_CTL)).fetchone()
        if r is None or (r["state"] not in RELAY_ACTIVE and state != r["state"]):
            conn.rollback()
            return 0
        d = _relay_dict(r)["d"]
        d.update(upd)
        cur = conn.execute("UPDATE session_ctl SET state=?, detail=?, updated=? WHERE id=? AND kind=?",
                           (state, json.dumps(d, ensure_ascii=False), _now(), int(rid), RELAY_CTL))
        conn.commit()
        return cur.rowcount
    except BaseException:
        conn.rollback()
        raise


def relay_unfinished(conn):
    """끝나지 않은(`RELAY_ACTIVE`) relay 행 모두 — 낡았든 아니든, id 순, `d` 포함. 콘솔 재기동 복구가 읽는다(그 스레드는 이제 없다)."""
    marks = ",".join("?" * len(RELAY_ACTIVE))
    return [_relay_dict(r) for r in conn.execute(
        f"SELECT * FROM session_ctl WHERE kind=? AND sid='' AND state IN ({marks}) ORDER BY id",
        (RELAY_CTL, *RELAY_ACTIVE))]


def relay_done_rows(conn, iid):
    """그 이슈의 끝난(`done`) relay 행들 — id 순, `d` 포함. 대화 면 이음매가 읽는다."""
    return [_relay_dict(r) for r in conn.execute(
        "SELECT * FROM session_ctl WHERE issue_id=? AND kind=? AND sid='' AND state='done' ORDER BY id",
        (int(iid), RELAY_CTL))]


# 받아 둔 글 — `issue_session_chat` 행 `state='held'`, `sid=''`, `via='relay'`, `reason` 은 넘길 갈래(first·gap·queue·after).
# 깨우기 일의 `held` 는 늘 `sid` 가 차 있고 `via` 가 비어 갈린다.
_PARKED = "state='held' AND via='relay' AND sid=''"


def park_chat(conn, iid, mid, text, fids, *, kind, resend_of=None, once=""):
    """받아 둔 글 한 행 → id. 넘긴 세션이 뜨면 `unpark_chat` 이 받는 세션을 적는다. `resend_of` 는 넘기는 중에 누른 「다시
    보내기」의 옛 행 id 다 — 보통 다시 보내기와 같이 새 행에 실어 옛 행이 「다시 보냈다」가 된다(`session_chat_resent`)."""
    return add_session_chat(conn, iid, "", mid, "socket", text, fids, state="held", reason=kind, via="relay",
                            resend_of=resend_of, once=once)


def repark_chat(conn, cid, *, kind, only_from):
    """있는 글 행을 받아 둠으로 돌린다(`sid=''`·`via='relay'`·`reason=kind`) → 바뀐 행 수. 지금 상태가 `only_from` 일 때만. 빼라는 글
    (`via='drop'`, 이슈 #20705)은 갈래 대신 표지를 `reason='drop'` 에 둔다 — 넘길 때 되찾는다(`unpark_chat`). 빼려던 글도 함께 받아
    두고, 이미 읽은 글이라도 새 세션이 이어받을 일이라 거두지 않고 데려간다."""
    cur = conn.execute(
        "UPDATE issue_session_chat SET state='held', sid='', reason=CASE via WHEN 'drop' THEN 'drop' ELSE ? END, via='relay',"
        " updated=? WHERE id=? AND state=?",
        (kind, _now(), int(cid), only_from))
    conn.commit()
    return cur.rowcount


def parked_chats(conn, iid):
    """그 이슈의 받아 둔 글 — id 순."""
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM issue_session_chat WHERE issue_id=? AND {_PARKED} ORDER BY id", (int(iid),))]


def parked_issues(conn):
    """받아 둔 글이 있는 이슈 번호들 — 오름차순. 5분 점검과 재기동 복구가 넘길 곳을 찾는다."""
    return [int(r[0]) for r in conn.execute(
        f"SELECT DISTINCT issue_id FROM issue_session_chat WHERE {_PARKED} ORDER BY issue_id")]


def unpark_chat(conn, cid, *, sid, state):
    """받아 둔 행을 받는 세션에 넘긴다(`sid`·`state`, `via` 는 둔다 — 뜻 줄 「n회차에 넘김」) → 바뀐 행 수. 받아 둔 행일 때만. 빼라는 글은
    `via='drop'` 으로 돌아온다(`repark_chat`)."""
    cur = conn.execute("UPDATE issue_session_chat SET sid=?, state=?, via=CASE reason WHEN 'drop' THEN 'drop' ELSE via END,"
                       f" reason=CASE reason WHEN 'drop' THEN '' ELSE reason END, updated=? WHERE id=? AND {_PARKED}",
                       (sid, state, _now(), int(cid)))
    conn.commit()
    return cur.rowcount


def unpark_hold(conn, cid, *, sid):
    """넘기기에 실패해 받아 둔 행을 들고 있던 글(`hold`)로 되돌린다(이슈 #20705) → 바뀐 행 수. `due` 는 받아 둘 때 안 건드려 그대로다.
    받아 둔 표지(`via`)와 갈래(`reason`)는 비우되, 「끝난 뒤」 바람(`after`)은 남긴다."""
    cur = conn.execute("UPDATE issue_session_chat SET sid=?, state='hold', via='',"
                       f" reason=CASE reason WHEN 'after' THEN 'after' ELSE '' END, updated=? WHERE id=? AND {_PARKED}",
                       (sid, _now(), int(cid)))
    conn.commit()
    return cur.rowcount


def drop_parked_chat(conn, iid, cid):
    """받아 둔 행을 지운다 → 지운 행 수. 그 이슈의 받아 둔 행일 때만 — 보낸 글·깨우기 `held` 는 0. 첨부는 부른 쪽이 거둔다."""
    cur = conn.execute(f"DELETE FROM issue_session_chat WHERE id=? AND issue_id=? AND {_PARKED}", (int(cid), int(iid)))
    conn.commit()
    return cur.rowcount


# ------------------------------------------- 프로젝트 첨부 파일(이슈 #240 1항)
# 위 4함수의 project_id 축 미러 — 본문 파일은 project_file 모듈.

# ------------------------------------------------------- 요약설명(이슈 #552)

def summary_start(conn, iid, model, *, now, cutoff, abandoned):
    """요약 한 판을 연다 → 새 행 id, 이미 살아 있는 running 이 있으면 None.

    두 문장을 한 트랜잭션에서 친다. ① 그 이슈의 묵은 running(started < cutoff —
    콘솔 재시작으로 스레드가 죽은 행)을 `abandoned` 사유의 error 로 닫고
    ② 살아 있는 running(started >= cutoff)이 없을 때만 새 running 을 넣는다.
    ②는 조회와 삽입을 **한 문장**(`INSERT … SELECT … WHERE NOT EXISTS`)으로 쳐서,
    폰에서 두 번 탭해 요청이 겹쳐도 행이 둘 서지 않는다 — ①의 UPDATE 가 쓰기
    잠금을 먼저 잡으므로 둘째 요청의 NOT EXISTS 는 첫째의 커밋 뒤에 돈다.

    rowcount 로 가른다: 삽입이 0행이면 `lastrowid` 는 **이전 값 그대로**다(계획
    실측). 시각 정책(창 길이)은 부르는 쪽(`issue_summary`)이 `cutoff` 로 준다."""
    conn.execute(
        "UPDATE issue_summary SET state='error', error=?, finished=?"
        " WHERE issue_id=? AND state='running' AND started<?",
        (abandoned, now, iid, cutoff))
    cur = conn.execute(
        "INSERT INTO issue_summary(issue_id, state, model, started)"
        " SELECT ?, 'running', ?, ? WHERE NOT EXISTS ("
        "SELECT 1 FROM issue_summary WHERE issue_id=? AND state='running'"
        " AND started>=?)",
        (iid, model, now, iid, cutoff))
    conn.commit()
    return cur.lastrowid if cur.rowcount == 1 else None


def summary_finish(conn, sid, *, state, body="", error="", basis=None,
                   cost_usd=None, duration_ms=None, model=None, now=None):
    """running 행을 done/error 로 닫는다 → 닫았으면 True. `model` 은 실제로 부른 모델이고, 안 주면 열 때 적은 것이 남는다.

    **running 일 때만** 닫는다. 묵은 행으로 판정돼 이미 error 로 닫힌 뒤에 늦게
    끝난 스레드가 결과를 덮으면, 화면은 「중단됨」을 봤는데 기록은 done 이 되어
    두 표시가 갈린다."""
    if state not in ("done", "error"):
        raise ValueError(f"요약 종료 상태가 아니다: {state!r}")
    cur = conn.execute(
        "UPDATE issue_summary SET state=?, body=?, error=?, basis=?, cost_usd=?,"
        " duration_ms=?, model=COALESCE(?, model), finished=? WHERE id=? AND state='running'",
        (state, body or "", error or "",
         json.dumps(basis or {}, ensure_ascii=False), cost_usd, duration_ms,
         model, now or _now(), sid))
    conn.commit()
    return cur.rowcount > 0


def summaries_for(conn, iid):
    """그 이슈의 요약 이력 — 최신이 위(id 내림차순). 카드 머리 상태는 첫 행이 정한다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_summary WHERE issue_id=? ORDER BY id DESC", (iid,))]


def add_project_file(conn, pid, name, nbytes, note=""):
    clean = (name or "").strip() or "file"
    cur = conn.execute(
        "INSERT INTO project_file(project_id,name,bytes,created,note)"
        " VALUES(?,?,?,?,?)", (pid, clean, int(nbytes), _now(), note_clean(note)))
    conn.commit()
    return cur.lastrowid


def set_project_file_note(conn, pid, fid, note):
    """set_file_note 의 프로젝트 축 미러."""
    cur = conn.execute("UPDATE project_file SET note=? WHERE id=? AND project_id=?",
                       (note_clean(note), fid, pid))
    conn.commit()
    return cur.rowcount > 0


def project_files_for(conn, pid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM project_file WHERE project_id=? ORDER BY id DESC",
        (pid,))]


def get_project_file(conn, pid, fid):
    """그 프로젝트 소속일 때만 — get_file 과 같은 경계(남의 fid 조회 차단)."""
    r = conn.execute("SELECT * FROM project_file WHERE id=? AND project_id=?",
                     (fid, pid)).fetchone()
    return dict(r) if r else None


def delete_project_file(conn, pid, fid):
    cur = conn.execute("DELETE FROM project_file WHERE id=? AND project_id=?",
                       (fid, pid))
    conn.commit()
    return cur.rowcount > 0


# ----------------------------------------------------- 진단 무시 기억(이슈 #51)

def scan_dismiss_add(conn, a, b):
    """중복 의심쌍 "서로 다른 일" 판정을 기억한다 — 같은 쌍은 진단 탭이 다시
    묻지 않는다. 성공 None, 거절 사유 문자열(set_parent 반환 계약과 동일).
    (a,b) 는 a<b 정규화 저장, 재등록은 INSERT OR IGNORE 멱등."""
    try:
        a, b = int(a), int(b)
    except (TypeError, ValueError):
        return "이슈 번호가 아니다"
    if a == b:
        return "같은 이슈다"
    if a > b:
        a, b = b, a
    if get(conn, a) is None or get(conn, b) is None:
        return "없는 이슈다"
    conn.execute(
        "INSERT OR IGNORE INTO scan_dismiss(a,b,created) VALUES(?,?,?)",
        (a, b, _now()))
    conn.commit()
    return None


def scan_dismissed(conn):
    """무시 판정 쌍 전체 — {(a,b)} (a<b). similar_pairs 의 필터 재료."""
    return {(r["a"], r["b"])
            for r in conn.execute("SELECT a, b FROM scan_dismiss")}


def scan_dismiss_clear(conn):
    """무시 기억 전부 비우기 — 오클릭 복구 길(진단 탭 [기억 비우기])."""
    conn.execute("DELETE FROM scan_dismiss")
    conn.commit()


# --------------------------------------------------------- 병합(이슈 #70 3항)

def is_merge_source(conn, iid):
    """iid 가 어느 병합의 원본으로 박제돼 있으면 True — 두 병합이 같은 원본을
    공유하면 prev_state 가 갈라지므로 등록·발사 양쪽이 이걸로 거른다."""
    return conn.execute(
        "SELECT 1 FROM issue_merge_src WHERE issue_id=? LIMIT 1",
        (iid,)).fetchone() is not None


def merge_register(conn, src_ids, title, body):
    """N 이슈 → 병합 이슈 1건. 성공 (new_id, None), 거절 (None, 사유).

    거절 조건: 2건 미만·중복 제거 후 2건 미만·없는 이슈·이미 done 인 이슈
    (닫힌 판을 병합하는 것은 재편이 아니라 이력 조작이다)·이미 다른 병합의
    원본인 이슈(롤백 대상이 두 병합에 걸리면 prev_state 가 갈라진다).

    원본은 done 으로 전이하되 **이전 상태와 닫히며 비는 예약·태그를 issue_merge_src 에
    박제**한다 — 롤백(merge_rollback)이 그 값으로 되돌린다. 계보(parent_id)는 건드리지
    않는다: 원본이 이미 다른 사슬의 구성원일 수 있고, 병합은 후속이 아니다.
    태그·프로젝트 연결은 합집합으로 승계한다. size 는 원본 중 최댓값(전부
    미지정이면 M).

    create 이후의 실패(로그·전이)는 호출자에게 예외로 올라간다 — 등록은 이미
    사실이라 호출자(issues.handle_merge_api)가 정직하게 부분 성공을 말한다."""
    ids = []
    for x in src_ids:
        s = str(x).strip()
        if not s.isdecimal():
            return None, f"이슈 번호가 아니다: {s[:20]}"
        i = int(s)
        if i not in ids:
            ids.append(i)
    if len(ids) < 2:
        return None, "병합은 서로 다른 이슈 2건 이상부터다"
    title = (title or "").strip()
    if not title:
        return None, "병합 이슈 제목이 비었다"
    rows = []
    for i in ids:
        r = get(conn, i)
        if r is None:
            return None, f"없는 이슈다: #{i}"
        if r["state"] == "done":
            return None, f"#{i} 는 이미 완료다 — 완료 이슈는 병합 대상이 아니다"
        if r["is_req"]:
            return None, f"#{i} 는 요건이다 — 요건은 병합 대상이 아니다"
        if secretary_ledger.is_secretary(r):    # 병합은 원본을 닫고 태그를 새 이슈에 옮긴다(이슈 #20111)
            return None, f"#{i} 는 조수 이슈다 — 병합 대상이 아니다"
        if is_merge_source(conn, i):
            return None, f"#{i} 는 이미 다른 병합의 원본이다 — 먼저 그쪽을 롤백해라"
        rows.append(r)
    # 판 밖 발사 표식 둘은 합집합에서 뺀다(이슈 #768 F1b) — 병합 이슈는 새
    # 사람 판단물이라, 대기 상태(판밖발사·wait:slot)를 그대로 들고 가면 다음
    # tick 이 사람 심사 없이 그걸 띄운다. 계정 여유 대기 `wait:acct`(이슈 #20259)와 다른 PC 대기 `wait:pc`(이슈 #20676)도 같은 까닭으로 뺀다.
    tags = ",".join(dict.fromkeys(
        t for r in rows for t in (r["tags"] or "").split(",")
        if t and t not in (*SPAWN_TAGS, WAIT_SLOT_TAG, *LINE_TAGS, WAIT_PC_TAG, NO_LAUNCH_TAG)))
    # 병합 크기(이슈 #703 크기 게이트 — brief 표 밖의 14번째 자리, AST 그물이
    # 실측으로 잡았다) — 원본 중 가장 큰 값을 쓴다. 합친 일이 부분집합보다
    # 작을 리는 없다는 가정이고, 원본이 전부 미지정(게이트 이전 구버전
    # 이슈)이면 공장값과 같은 M 이다.
    sizes = [r["size"] for r in rows if r["size"]]
    size = max(sizes, key=SIZES.index) if sizes else "M"
    # 요건 승계(이슈 #1556) — 원본들이 같은 요건에 달려 있으면 병합 이슈도 거기 달고, 둘 이상에 걸치면 비운다.
    reqs = {r["req_id"] for r in rows if r["req_id"] is not None}
    # 프로젝트 연결은 만들 때 넘긴다 — 팀 판정이 만들 때 한 번에 선다(이슈 #2294 판 C 3.6)
    pids = list(dict.fromkeys(
        p["id"] for r in rows for p in projects_of_issue(conn, r["id"])))
    new_id = create(conn, title, body=body or "", tags=tags, size=size,
                    req_id=reqs.pop() if len(reqs) == 1 else None, inherit_req=False, projects=pids)
    if new_id is None:
        return None, "병합 이슈를 만들지 못했다"
    # 선행 승계(이슈 #192 I2 수리, 2026-08-27 최종 리뷰) — **복사**다, 이동이
    # 아니다. 원본(src) 간선을 그대로 남겨두면 롤백(merge_rollback)은 병합
    # 이슈 delete() 의 양방향 소거(`issue_dep WHERE issue_id=? OR dep_id=?`)
    # 만으로 원상복구된다 — 새 간선을 지우기만 하면 원본 간선이 그대로 살아
    # 있어 별도 간선 원장이 필요 없다. src 는 바로 아래서 done 으로 전이해
    # open_blockers_map(WHERE b.state != 'done') 에 안 세이므로, 원본 간선이
    # 남아 있어도 화면 알약이 이중으로 보이지 않는다. 병합 시점에 모든 열린
    # 선행자가 새 이슈로 재배선될 뿐 아무도 "완전히 풀리지" 않으므로(내부
    # 간선은 스킵, 그 외엔 항상 X→new_id 로 계속 막혀 있다) 해제 알림은
    # 설계상 발생하지 않는다 — 이 경로엔 notify 배선을 두지 않는다.
    src_id_set = set(ids)
    dep_skips = []
    for r in rows:
        rid = r["id"]
        # inbound: X → src ⇒ X → new_id. X 가 원본 집합 밖이고 열려 있을
        # 때만(원본끼리의 간선은 양쪽 다 이 병합으로 닫히니 승계 의미가
        # 없다 — 내부 간선 스킵).
        for x in conn.execute(
                "SELECT issue_id FROM issue_dep WHERE dep_id=?", (rid,)):
            xid = x["issue_id"]
            if xid in src_id_set:
                continue
            xrow = get(conn, xid)
            if xrow is None or xrow["state"] == "done":
                continue
            err = add_dep(conn, xid, new_id)
            if err:
                # 거절(자기참조·순환 등)은 실패가 아니라 스킵이다 — add_dep
                # 의 기존 안전장치를 그대로 신뢰한다(reject string 계약).
                dep_skips.append(f"#{xid}→#{new_id}: {err}")
        # outbound: src → Y ⇒ new_id → Y. Y 가 원본 집합·new_id 자신 밖일
        # 때만 — done 인 Y 는 add_dep 이 알아서 거절한다(의도된 스킵, 이미
        # 완료된 선행을 다시 걸 이유가 없다).
        for y in conn.execute(
                "SELECT dep_id FROM issue_dep WHERE issue_id=?", (rid,)):
            yid = y["dep_id"]
            if yid in src_id_set or yid == new_id:
                continue
            err = add_dep(conn, new_id, yid)
            if err:
                dep_skips.append(f"#{new_id}→#{yid}: {err}")
    cur = conn.execute("INSERT INTO issue_merge(new_issue_id,at) VALUES(?,?)",
                       (new_id, _now()))
    mid = cur.lastrowid
    for r in rows:
        dropped = ",".join(t for t in (r["tags"] or "").split(",") if t in WAIT_TAGS_DROPPED_ON_DONE)
        conn.execute(
            "INSERT INTO issue_merge_src(merge_id,issue_id,prev_state,resv_at,resv_cond,resv_woke,dropped_tags,"
            "wait_until,wait_since,wait_note) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (mid, r["id"], r["state"], r["resv_at"], r["resv_cond"], r["resv_woke"], dropped,
             (r["archived_until"] or "") if r["wait_since"] else "", r["wait_since"], r["wait_note"]))
    conn.commit()
    names = " ".join(f'#{r["id"]}' for r in rows)
    log_line = f"[병합] {names} 를 병합해 생성"
    if dep_skips:
        log_line += " — 선행 승계 보류: " + "; ".join(dep_skips)
    add_log(conn, new_id, log_line)
    for r in rows:
        # update() 경로를 태워 done_at·close 이벤트·rank 정리를 재사용한다.
        update(conn, r["id"], state="done")
        add_log(conn, r["id"],
                f"[병합] #{new_id} 로 병합됨 — 롤백은 #{new_id} 상세에서")
    return new_id, None


def merge_of(conn, new_issue_id):
    """new_issue_id 가 병합 결과면 {"id","at","srcs":[{issue_id,prev_state,
    resv(합칠 때의 장부 없는 예약 (날짜, 조건, 깨웠는데 안 뜬 까닭)),
    dropped_tags(닫히며 떨어진 태그, 쉼표로 이은 글),
    recheck(합칠 때의 다시 챙길 날 (날짜, 첫날, 기다리는 것), 없었으면 빈 글 셋 — 이슈 #20147),
    title(현재, 지워졌으면 None)}]}, 아니면 None."""
    m = conn.execute(
        "SELECT * FROM issue_merge WHERE new_issue_id=? ORDER BY id DESC"
        " LIMIT 1", (new_issue_id,)).fetchone()
    if m is None:
        return None
    srcs = []
    for s in conn.execute(
            "SELECT issue_id, prev_state, resv_at, resv_cond, resv_woke, dropped_tags, wait_until, wait_since, wait_note"
            " FROM issue_merge_src WHERE merge_id=?"
            " ORDER BY issue_id", (m["id"],)):
        row = get(conn, s["issue_id"])
        srcs.append({"issue_id": s["issue_id"], "prev_state": s["prev_state"],
                     "resv": (s["resv_at"], s["resv_cond"], s["resv_woke"]),
                     "dropped_tags": s["dropped_tags"],
                     "recheck": (s["wait_until"], s["wait_since"], s["wait_note"]),
                     "title": row["title"] if row else None})
    return {"id": m["id"], "at": m["at"], "srcs": srcs}


def merge_rollback(conn, new_issue_id):
    """병합 해제 — 원본들을 박제된 이전 상태로 복원하고 병합 이슈를 지운다.
    성공 (복원된 id 목록, None), 병합 기록이 없으면 (None, 사유),
    복원은 됐는데 삭제만 실패하면 (복원된 id 목록, 사유) — 호출자는 restored
    유무로 "아무것도 안 됨"과 "반만 됨"을 갈라 정직하게 말해야 한다(독립
    리뷰 I1 계열: post-commit 실패를 '변화 없음'으로 접지 마라).

    지워진 원본은 건너뛴다(복원할 행이 없다). 병합 **기록**은 delete() 가
    이슈와 함께 지운다(리뷰 I2) — 삭제가 실패하면 기록·이슈가 함께 남아
    롤백 재시도가 가능하고(이미 복원한 원본은 열려 있어 건너뛴다), 기록만
    사라져 롤백 길이 없어지는 상태는 만들어지지 않는다. 병합 이슈에 딸린
    리포트·첨부 **파일** 정리는 호출자 몫(delete() 관례와 같다).

    닫히며 빈 것도 되살린다 — 장부 없는 예약(이슈 #20018)과 떨어진 태그(이슈 #20058). 닫힌 뒤 붙은 태그는 남는다. 날짜가 이미
    지났으면 지난 예약으로 세운다. 그대로 되살리면 다음 08:00 이 몇 달 전 날짜로 띄운다.

    원본이 아직 닫혀 있을 때만 복원한다. 사람이 손으로 다시 연 원본은 상태·예약·태그를 모두 그대로 두고 복원 목록에도 안 넣는다 —
    진행 중으로 연 것을 앞 상태(열림)로만 되돌리면 「사람이 띄울 판」 표식 없는 이슈를 승인 대기열이 집는다.

    병합 이슈가 팀 이슈면 아무것도 바꾸기 전에 `TeamRecordLocked` 다(이슈 #2294 판 C 3.3) — 원본만 복원되고 지우기가
    막히는 반쪽 롤백을 만들지 않는다."""
    refuse_team_locked(conn, "issue", new_issue_id)
    m = merge_of(conn, new_issue_id)
    if m is None:
        return None, "병합 기록이 없다 — 이 이슈는 병합 결과가 아니다"
    restored = []
    for s in m["srcs"]:
        iid = s["issue_id"]
        # 쓰기 잠금을 쥐고 읽어 원본 하나를 한 커밋으로 되살린다 — 예약이나 「사람이 띄울 판」 표식 없이 열린 순간이 있으면 승인
        # 대기열이 그 이슈를 집는다.
        conn.execute("BEGIN IMMEDIATE")
        row = get(conn, iid)
        if row is None:
            conn.rollback()
            continue
        if row["state"] != "done":
            add_log(conn, iid, f"[병합 롤백] #{new_issue_id} 병합 해제 — 이미 다시 열려 있어 그대로 뒀다", commit=False)
            conn.commit()
            continue
        at, cond, woke = s["resv"]
        if at:
            resv_set(conn, iid, at, cond, commit=False)
            if woke or at < today_str():
                resv_woke(conn, iid, at, woke or "blocked: 합치기를 풀 때 이미 지난 날짜였다", commit=False)
        # 다시 챙길 날(이슈 #20147) — 지난 날짜도 그대로 되살린다. 그날이 지났으면 곧 챙길 차례다(문은 날짜가 지나도 닫혀 있다).
        rc_until, rc_since, rc_note = s["recheck"]
        if rc_until and rc_since:
            recheck_restore(conn, iid, rc_until, rc_since, rc_note, log=False, commit=False)
        dropped = s["dropped_tags"]
        update(conn, iid, state=s["prev_state"], tags=f"{row['tags'] or ''},{dropped}", commit=False)
        add_log(conn, iid,
                f"[병합 롤백] #{new_issue_id} 병합 해제 — "
                f"{STATE_LABEL.get(s['prev_state'], s['prev_state'])} 상태로 복원"
                + (f", {at[5:]} 예약도 되살림" if at else "")
                + (f", 태그 {dropped.replace(',', ', ')} 되살림" if dropped else ""), commit=False)
        conn.commit()
        restored.append(iid)
    try:
        delete(conn, new_issue_id)
    except sqlite3.Error as e:
        return restored, (f"원본 {len(restored)}건은 복원됐지만 병합 이슈 "
                          f"삭제가 실패했다({e}) — 롤백을 다시 누르면 "
                          "삭제부터 재시도된다")
    return restored, None


# ---------------------------------------------------------------- 프로젝트

def project_create(conn, key, name):
    """프로젝트 하나. key 형식·이름 공백·key 중복이면 None.

    삭제 함수는 일부러 없다 — state='done' 보관만. 지우면 이슈의 project_id 가
    고아가 되는 경로가 생기는데, 그 경로 자체를 만들지 않는 쪽이 싸다."""
    key = (key or "").strip()
    name = (name or "").strip()
    if not PROJECT_KEY_RE.fullmatch(key) or not name:
        return None
    now = _now()
    try:
        cur = conn.execute(
            "INSERT INTO project(key,name,state,brief,created,updated)"
            " VALUES(?,?,'active','',?,?)", (key, name, now, now))
    except sqlite3.IntegrityError:
        return None
    conn.commit()
    return cur.lastrowid


def project_get(conn, key_or_id):
    """key(문자열) 또는 id(정수)로 한 행. 없으면 None."""
    if isinstance(key_or_id, int):
        r = conn.execute("SELECT * FROM project WHERE id=?",
                         (key_or_id,)).fetchone()
    else:
        r = conn.execute("SELECT * FROM project WHERE key=?",
                         (key_or_id,)).fetchone()
    return dict(r) if r else None


def project_list(conn):
    """전체 목록 + 열린 이슈 수(open_count). active 먼저, 그 안에선 최근 갱신순."""
    rows = conn.execute(
        "SELECT p.*, (SELECT COUNT(*) FROM issue_task i"
        "  JOIN issue_project ip ON ip.issue_id=i.id"
        "  WHERE ip.project_id=p.id AND i.state<>'done') AS open_count"
        " FROM project p"
        " ORDER BY (p.state='active') DESC, p.updated DESC")
    return [dict(r) for r in rows]


def project_overview(conn):
    """`/projects` 목록의 행 — 전체 프로젝트를 마지막 활동(`active_at`) 늦은 순으로, 이슈 수(`issue_count`)·열린 수(`open_count`)와 함께.

    활동은 달린 이슈의 기록과 브리프 고침 가운데 늦은 것이고, 둘 다 없으면 만든 때다. 셈은 조각을 뺀다(`issue_task`, `project_list` 의
    `open_count` 와 같은 수). 질의 하나다 — 기록은 달린 이슈마다 색인(`idx_log_issue`)으로 찾고 표를 훑지 않는다."""
    return [dict(r) for r in conn.execute(
        "SELECT p.*, COALESCE(t.n,0) AS issue_count, COALESCE(t.open_n,0) AS open_count,"
        " COALESCE(NULLIF(MAX(COALESCE(t.at,''),COALESCE(r.at,'')),''),p.created) AS active_at"
        " FROM project p"
        " LEFT JOIN (SELECT ip.project_id AS pid, COUNT(*) AS n, SUM(i.state<>'done') AS open_n,"
        "   MAX((SELECT MAX(l.at) FROM issue_log l WHERE l.issue_id=i.id)) AS at"
        "   FROM issue_project ip JOIN issue_task i ON i.id=ip.issue_id GROUP BY ip.project_id) t ON t.pid=p.id"
        " LEFT JOIN (SELECT project_id AS pid, MAX(at) AS at FROM project_rev GROUP BY project_id) r ON r.pid=p.id"
        " ORDER BY active_at DESC, p.id DESC")]


def project_update(conn, pid, *, name=None, state=None, app_id=None,
                   branch=None, maint=None, support_url=None):
    """이름·상태·appId·브랜치·유지보수 표기. 빈 이름은 그 키만 버린다(issue.update 와 같은 계약 — 여기서
    False 로 되돌리면 함께 고친 상태까지 잃는다). 상태는 허용 목록 밖이면 False.
    app_id·branch 는 빈 값 허용(지우기). support_url 은 issue 와 같은 저장
    게이트(SUPPORT_URL_RE — href 가 되는 값)를 탄다."""
    sets, vals = [], []
    if name is not None and (name or "").strip():
        sets.append("name=?")
        vals.append(name.strip())
    if app_id is not None:
        sets.append("app_id=?")
        vals.append(app_id.strip())
    if branch is not None:
        sets.append("branch=?")
        vals.append(branch.strip())
    if maint is not None:
        sets.append("maint=?")
        vals.append(1 if maint in (1, "1", True, "on") else 0)
    if support_url is not None:
        support_url = (support_url or "").strip()
        if support_url and not SUPPORT_URL_RE.match(support_url):
            return False
        sets.append("support_url=?")
        vals.append(support_url)
    if state is not None:
        if state not in PROJECT_STATES:
            return False
        sets.append("state=?")
        vals.append(state)
    if not sets:
        return False
    sets.append("updated=?")
    vals += [_now(), pid]
    cur = conn.execute(f"UPDATE project SET {','.join(sets)} WHERE id=?", vals)
    conn.commit()
    return cur.rowcount > 0


def brief_set(conn, pid, brief, note="", author=""):
    """브리프를 새 판으로 교체 — 현재값 갱신 + project_rev 에 새 판 스냅샷
    append. 이력은 절대 파괴하지 않는다(되돌리기도 새 판으로 쌓인다).

    같은 본문 재제출은 False(no-op) — 세션이 갱신 없이 재실행해도 이력이
    오염되지 않는다. 상한 초과·없는 프로젝트도 False. 호출자가 세 경우를
    구분해야 하면 project_get·길이 검사를 먼저 한다(handle_brief_raw 참조)."""
    brief = (brief or "").strip()
    if len(brief) > MAX_BRIEF_CHARS:
        return False
    row = project_get(conn, pid) if isinstance(pid, int) else None
    if row is None:
        return False
    if brief == row["brief"]:
        return False
    now = _now()
    conn.execute("UPDATE project SET brief=?, updated=? WHERE id=?",
                 (brief, now, pid))
    conn.execute(
        "INSERT INTO project_rev(project_id,brief,note,author,at)"
        " VALUES(?,?,?,?,?)", (pid, brief, (note or "").strip(),
                               (author or "").strip(), now))
    conn.commit()
    return True


# ---------------------------------------------------------------- 배치 잡
#
# v1(잡 1행 = 시각 1행)에서 v2(잡 + 스케줄 N행)로 갈라졌다(이슈 #146). 소진
# 슬롯(last_run)이 잡이 아니라 스케줄에 산다 — 09:00 소진이 18:00 몫을
# 덮어 저녁 push 가 영영 안 뜨던 사고(08-21 실측, push 를 아침·저녁 잡
# 2벌로 복제해 우회하다 그중 하나가 깨졌다)의 근본 수리다. `batch_job_upsert`
# 는 이 판에서 없어진다 — 배포마다 시드를 덮어 쓰던 동작 자체가 원인의 절반
# 이었다(#130 의 override 칸이 그 흉터).

def batch_jobs(conn):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM batch_job ORDER BY name")]


def batch_job(conn, jid):
    r = conn.execute("SELECT * FROM batch_job WHERE id=?", (jid,)).fetchone()
    return dict(r) if r else None


def batch_job_by_key(conn, catalog_key):
    """카탈로그 키로 잡 한 행(이슈 #240 B1). 같은 키의 잡이 둘이면 **id 가
    작은 쪽**(먼저 선 것) — `ensure_catalog_jobs` 가 키마다 하나만 세우므로
    정상 DB 에선 하나뿐이고, 둘인 상태는 사람이 손으로 만든 것이라 여기서
    고르지 않고 안정된 순서로만 답한다. 없으면 None."""
    if not catalog_key:
        return None
    r = conn.execute("SELECT * FROM batch_job WHERE catalog_key=? ORDER BY id",
                     (catalog_key,)).fetchone()
    return dict(r) if r else None


def batch_job_create(conn, key, catalog_key, name, enabled=True, *, repo_key="",
                     trigger="schedule"):
    """잡 하나. key 중복이면 None(호출부가 -2, -3 으로 파생 키를 다시 만든다).
    `enabled=False` 는 꺼진 채 태어난다(카탈로그 `seed_enabled`, 이슈 #1102).
    `repo_key`·`trigger` 는 저장소 작업 행(이슈 #1155) — 카탈로그 잡은 기본값 그대로다."""
    now = _now()
    try:
        cur = conn.execute(
            "INSERT INTO batch_job(key,catalog_key,name,enabled,last_status,"
            "repo_key,trigger,created,updated) VALUES(?,?,?,?,'',?,?,?,?)",
            (key, catalog_key, name, 1 if enabled else 0, repo_key, trigger, now, now))
    except sqlite3.IntegrityError:
        return None
    conn.commit()
    return cur.lastrowid


def batch_jobs_of_repo(conn, repo_key):
    """그 저장소의 작업 행(이슈 #1155) — 만든 순. 빈 키는 카탈로그 잡이라 늘 빈 목록이다."""
    if not repo_key:
        return []
    return [dict(r) for r in conn.execute(
        "SELECT * FROM batch_job WHERE repo_key=? ORDER BY id", (repo_key,))]


def batch_job_set_trigger(conn, jid, trigger):
    """저장소 작업 행의 트리거를 선언대로 바로잡는다(이슈 #1155) — 트리거는 선언 소유다(스케줄은 화면 소유)."""
    conn.execute("UPDATE batch_job SET trigger=?, updated=? WHERE id=?", (trigger, _now(), jid))
    conn.commit()


def batch_job_set_hook(conn, jid, due, tip, *, prev_due):
    """push 훅 대기를 쓴다 — 지금 `hook_due` 가 `prev_due` 와 같을 때만(조건부, `batch_sched_claim` 과
    같은 모양). 선점(`due=None`)과 되살리기가 같은 함수다. 썼으면 True — 진 쪽은 물러난다."""
    cur = conn.execute(
        "UPDATE batch_job SET hook_due=?, hook_tip=?, updated=? WHERE id=? AND hook_due IS ?",
        (due, tip or "", _now(), jid, prev_due))
    conn.commit()
    return cur.rowcount > 0


def batch_job_set_merge_hook(conn, jid, due, issues, *, prev_due, prev_issues):
    """락 밖 머지 훅의 대기를 쓴다(이슈 #2380) — 지금 `hook_due`·`hook_issues` 가 `prev_due`·`prev_issues` 와 같을
    때만(조건부). 세우기·묶기·선점(`due=None, issues=""`)·되살리기가 같은 함수다. 대기 시각이 초 단위라 같은 초의
    두 쓰기가 시각만으로는 안 갈린다 — 이슈 목록까지 대조해 묶인 번호를 잃지 않는다. 썼으면 True."""
    cur = conn.execute(
        "UPDATE batch_job SET hook_due=?, hook_issues=?, updated=? WHERE id=? AND hook_due IS ? AND hook_issues=?",
        (due, issues or "", _now(), jid, prev_due, prev_issues or ""))
    conn.commit()
    return cur.rowcount > 0


def repo_push_get(conn, repo_key):
    """그 저장소의 마지막으로 본 `origin/<base>` 끝(이슈 #1155). 행이 없으면 None — 첫 가동이다."""
    r = conn.execute("SELECT tip FROM repo_push WHERE repo_key=?", (repo_key,)).fetchone()
    return r["tip"] if r else None


def repo_push_set(conn, repo_key, tip):
    """그 저장소의 감지 상태를 적는다(있으면 덮는다)."""
    conn.execute(
        "INSERT INTO repo_push(repo_key, tip, updated) VALUES(?,?,?)"
        " ON CONFLICT(repo_key) DO UPDATE SET tip=excluded.tip, updated=excluded.updated",
        (repo_key, tip or "", _now()))
    conn.commit()


def batch_job_rename(conn, jid, name):
    conn.execute("UPDATE batch_job SET name=?,updated=? WHERE id=?",
                 (name, _now(), jid))
    conn.commit()


def batch_job_set_launch_opts(conn, jid, model, effort):
    """잡의 세션 발사 옵션(이슈 #477 Task 3). ''=지정 안 함(플래그 없음).

    **검증은 여기서 안 한다** — `batch_job_rename` 과 같은 결로 쓰기만 하고,
    허용목록 판정은 화면(`batch.handle_schedules`)과 발사 직전
    (`batch.job_launch_opts`)이 든다. 저장 계층에 목록을 한 벌 더 두면
    `defaults.SESSION_MODELS`·`claude_run.EFFORT_LEVELS` 정본이 셋으로
    갈린다."""
    conn.execute("UPDATE batch_job SET model=?,effort=?,updated=? WHERE id=?",
                 (model or "", effort or "", _now(), jid))
    conn.commit()


def batch_job_touch(conn, jid):
    """사람이 그 잡을 고쳤다는 표 — 잡 행의 `updated` 만 민다(이슈 #2310).

    스케줄 저장은 지난 오늘 몫을 미리 소진해 스케줄 행에 `batch_sched_claim` 과 똑같은 글자를 남긴다. 실행기의 선점은 잡 행을
    안 건드리므로 이 시각이 둘을 가른다(`batch._missed_slot`)."""
    conn.execute("UPDATE batch_job SET updated=? WHERE id=?", (_now(), jid))
    conn.commit()


def batch_job_delete(conn, jid):
    """잡과 그 스케줄을 지운다. **batch_run 은 남긴다** — 감사 기록이라
    session_event 가 이슈 FK CASCADE 를 안 거는 것과 같은 판단이다."""
    conn.execute("DELETE FROM batch_schedule WHERE job_id=?", (jid,))
    conn.execute("DELETE FROM batch_job WHERE id=?", (jid,))
    conn.commit()


def batch_set_enabled(conn, jid, on):
    conn.execute("UPDATE batch_job SET enabled=?,updated=? WHERE id=?",
                 (1 if on else 0, _now(), jid))
    conn.commit()


def batch_schedules(conn, job_id=None):
    if job_id is None:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM batch_schedule ORDER BY job_id, at")]
    return [dict(r) for r in conn.execute(
        "SELECT * FROM batch_schedule WHERE job_id=? ORDER BY at", (job_id,))]


def _batch_sched_add(conn, job_id, dow, at, last_run=None):
    """커밋 없이 기록만 — 호출자 트랜잭션에 편승한다(여러 쓰기를 한
    트랜잭션으로 묶어야 하는 자리). 단독 삽입은 `batch_sched_add` 를 써라."""
    now = _now()
    cur = conn.execute(
        "INSERT INTO batch_schedule(job_id,dow,at,enabled,last_run,created,"
        "updated) VALUES(?,?,?,1,?,?,?)", (job_id, dow, at, last_run, now, now))
    return cur.lastrowid


def batch_sched_add(conn, job_id, dow, at, last_run=None):
    rid = _batch_sched_add(conn, job_id, dow, at, last_run)
    conn.commit()
    return rid


def batch_sched_set(conn, sid, dow, at, *, last_run=None):
    """요일과 시각을 바꾼다. `last_run` 을 주면 소진 슬롯도 한 문장에 적는다 — 따로 적으면 그 틈에 다른 tick 이 지난 몫을 돌린다."""
    conn.execute("UPDATE batch_schedule SET dow=?,at=?,last_run=COALESCE(?,last_run),updated=? WHERE id=?",
                 (dow, at, last_run, _now(), sid))
    conn.commit()


def batch_sched_mark(conn, sid, last_run):
    """소진 슬롯 기록 — 저장(오늘 몫 이관)과 `batch_sched_claim` 실패 후의
    되돌리기가 여기를 지난다(발사 성공 경로는 `batch_sched_claim` 이 이미
    슬롯을 세웠으므로 다시 안 지난다 — 이슈 #146 최종 라운드)."""
    conn.execute("UPDATE batch_schedule SET last_run=?,updated=? WHERE id=?",
                 (last_run, _now(), sid))
    conn.commit()


def batch_sched_claim(conn, sid, prev_last_run, slot):
    """발사 **전에** 슬롯을 선점하는 조건부 UPDATE(compare-and-swap) —
    `merge_req_claim` 과 같은 이유·같은 모양이다.

    리뷰가 실측한 TOCTOU: 「지금 실행」(`run_one`)과 timer(`run_due`)가 각자
    커넥션으로 같은 스케줄을 읽고, 둘 다 `last_run` 이 아직 안 바뀐 걸 보고
    둘 다 `_launch`(ssh 타임아웃까지 최대 20초)를 탄다 — 슬롯 기록이 발사가
    **끝난 뒤**에야 쓰였기 때문이다. 그래서 순서를 뒤집는다: 발사 전에 먼저
    `WHERE last_run IS ?`(읽은 시점의 값과 지금 값이 같을 때만) 로 슬롯을
    선점한다. `IS` 는 `prev_last_run=None`(한 번도 안 돈 스케줄)도 SQLite 가
    `NULL` 비교로 바르게 다룬다. rowcount 가 0 이면 그 사이 다른 발사기가
    먼저 선점한 것이다 — 호출자는 `_launch` 를 타면 안 된다(진 쪽).

    이긴 쪽이 `_launch` 에 실패하고 그게 "정말 실패"(ssh 타임아웃이 **아님**)
    면, 선점한 값을 `batch_sched_mark` 로 되돌려야 한다 — 안 그러면 실패한
    실행이 슬롯을 거짓으로 먹어 다음 tick 도 건너뛴다. 타임아웃은 예외다
    (`_launch` 의 기존 계약 — 원격 세션이 떴을 수도 있어 슬롯을 일부러
    먹는다).

    **잡 행(`batch_job`)은 여기서 건드리지 않는다** — 배치 화면이 잡 행의 `updated` 로 사람의 저장과
    이 선점을 가른다(`batch._missed_slot`, 이슈 #2310)."""
    cur = conn.execute(
        "UPDATE batch_schedule SET last_run=?, updated=? "
        "WHERE id=? AND last_run IS ?",
        (slot, _now(), sid, prev_last_run))
    conn.commit()
    return cur.rowcount > 0


def batch_sched_delete(conn, sid):
    conn.execute("DELETE FROM batch_schedule WHERE id=?", (sid,))
    conn.commit()


def batch_mark_run(conn, jid, sched_id, slot, ok, detail="", consume=False,
                   touch_status=True, pc="", far_id="", owe="", instead=""):
    """실행 1건. `consume` 이면 그 **스케줄의** 슬롯을 소진한다.

    `touch_status=False` 는 D8 의 '건너뜀' 기록 전용이다 — 발사하지 않은 것이
    카드의 '마지막 결과' 를 덮으면 화면이 안 띄운 것을 띄웠다고 말한다.

    `pc`·`far_id` 는 작업자에서 도는 몫의 것이다(이슈 #20676, `batch._send_far`) → 새 행의 번호. `owe` 는 `batch_far_done` 의 것과 같다.
    `instead` 는 이 결과를 기다리던 행의 `far_id` 다 — 같은 커밋에서 걷는다."""
    if instead:
        conn.execute("DELETE FROM batch_run WHERE far_id=? AND detail=?", (instead, FAR_WAIT))
    rid = conn.execute(
        "INSERT INTO batch_run(job_id,schedule_id,at,slot,ok,detail,pc,far_id) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (jid, sched_id, _now(), slot, 1 if ok else 0, detail, pc, far_id)).lastrowid
    if consume and sched_id:
        conn.execute("UPDATE batch_schedule SET last_run=?,updated=? WHERE id=?",
                     (slot, _now(), sched_id))
    if touch_status:
        conn.execute("UPDATE batch_job SET last_status=?,updated=? WHERE id=?",
                     (detail, _now(), jid))
    if owe:
        conn.execute(_SETTING_PUT, (FAR_OWED + far_id, owe, _now()))
    conn.commit()
    return rid


FAR_OWED = "batch.far_owed."    # 진 줄마다 아직 안 나간 알림의 글(`setting`). 알린 회차가 지운다
FAR_LAND = "batch.far_land."    # 결과와 함께 온, 관제소가 아직 안 받은 값의 JSON(`setting`). 받은 회차가 지운다
FAR_ROUND = 24          # `batch_run.far_id` 에서 회차를 가리키는 앞자리
FAR_WAIT = "도는 중 — 결과를 기다린다"          # 작업자에 보낸 몫의 줄(이슈 #20676). 이 글로 끝나는 줄만 `batch.settle_far` 가 고친다
FAR_SKIP = "건너뜀 — 이 회차를 안 보냈다: "     # `batch._IDLE_RE` 가 읽는다


def batch_far_idle(r):
    """작업자의 줄이 결과가 아닌 까닭 — `wait` 도는 중, `skip` 안 보냈다, 결과면 빈 글. 둘 다 `ok=1` 이지만 성공도 실패도 아니다."""
    if r["ok"] and launch_open(r["detail"]) == "going":
        return "wait"
    if not (r.get("far_id") and r["ok"]):
        return ""
    return "wait" if r["detail"].endswith(FAR_WAIT) else "skip" if FAR_SKIP in r["detail"] else ""


LAUNCHING = "띄우는 중 — "             # 배치 세션을 띄우기 앞에 적는 줄(이슈 #20676). 띄운 쪽이 끝을 덮어쓰고, 도중에 죽었으면 `batch.settle_launching` 이 고친다
LAUNCH_UNSURE = "떴는지 모른다 — "     # 다른 PC 가 답을 안 준 줄. `batch.settle_launch` 가 고친다
LAUNCH_OPEN = LAUNCHING + "떴는지는 이 줄에 적힌다"
_LAUNCH_ROW = re.compile(rf"(?:\[수동[^\]\n]*\] )?(?:({re.escape(LAUNCH_OPEN)}\Z)|{re.escape(LAUNCH_UNSURE)})")


def launch_open(detail):
    """이력의 글이 아직 모르는 띄우기의 줄인가 — `going` 띄우는 중, `unsure` 답을 못 들었다, 아니면 빈 글. 꼴 전체로 가른다: 다른 작업의 결과가 이 글을
    옮겨 적을 수 있다(진 시험의 출력)."""
    m = _LAUNCH_ROW.match(detail or "")
    return "" if m is None else "going" if m[1] else "unsure"


def batch_launch_pending(conn, jid, before=None):
    """그 잡의 띄우기 가운데 떴는지 아직 모르는 가장 오래된 줄(띄우는 중이거나 답을 못 들었다), 없으면 None. `before` 를 주면 그 번호보다 앞의 것만
    본다 — 두 발사가 겹치면 뒤의 것만 물러선다."""
    return next((r for r in batch_launches_open(conn) if r["job_id"] == jid and r["id"] < (before or 1 << 62)), None)


def batch_launch_since(conn, jid, after):
    """`after` 번 줄 뒤에 그 잡이 세션을 띄웠거나 띄우는 중인가."""
    return any(launch_bg_id(r["detail"]) or launch_open(r["detail"])
               for r in batch_runs(conn, limit=1000, job_id=jid, after_id=after))


def batch_run_top(conn, jid):
    """그 잡의 가장 새 이력 줄의 번호, 없으면 0."""
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM batch_run WHERE job_id=?", (jid,)).fetchone()[0]


def batch_launches_open(conn):
    """떴는지 아직 모르는 줄 전부(`batch_job` 의 `key`·`name` 을 얹어, 오래된 것부터)."""
    return [dict(r) for r in conn.execute(
        "SELECT br.*, bj.key AS key, bj.name AS name FROM batch_run br LEFT JOIN batch_job bj ON bj.id=br.job_id"
        " WHERE instr(br.detail, ?)>0 OR instr(br.detail, ?)>0 ORDER BY br.id", (LAUNCHING, LAUNCH_UNSURE)) if launch_open(r["detail"])]


def batch_launch_work(conn, run, jid, display, since):
    """그 줄의 띄우기가 `work` 에 남긴 일 → 값과 결과가 사전인 행, 없으면 None. 다른 PC 에 보낸 것은 `tie.run` 으로, 이 PC 에 띄운 것은 이름과
    때로 찾는다. 줄의 번호를 안 실은 부탁(표식을 못 적고 띄웠다)은 끝나지 않은 것만 잡의 번호로 찾는다."""
    base = "SELECT id, state, payload, result, created, updated FROM work WHERE kind='session' AND json_valid(payload) AND "
    r = (conn.execute(base + f"{_ASKED} AND json_extract(payload,'$.tie.run')=? ORDER BY id DESC LIMIT 1", (run,)).fetchone()
         or conn.execute(base + f"{_ASKED} AND json_extract(payload,'$.tie.run') IS NULL AND json_extract(payload,'$.tie.batch')=?"
                         " AND state IN ('leased','started','uncertain') ORDER BY id DESC LIMIT 1", (jid,)).fetchone()
         or conn.execute(base + f"NOT {_ASKED} AND json_extract(payload,'$.display')=? AND created>=? ORDER BY id LIMIT 1", (display, since)).fetchone())
    return r and {**dict(r), "payload": json.loads(r["payload"]), "result": json.loads(r["result"] or "{}")}


def batch_run_end(conn, rid, was, ok, detail, at=""):
    """적어 둔 줄을 끝으로 고친다 → 고쳤나. 글이 `was` 그대로일 때만이다. 그 잡의 가장 새 줄이면 잡의 마지막 결과도 바꾼다. `at` 을 안 주면 지금이다."""
    n = conn.execute("UPDATE batch_run SET ok=?, detail=?, at=? WHERE id=? AND detail=?", (1 if ok else 0, detail, at or _now(), rid, was)).rowcount
    if n:
        conn.execute("UPDATE batch_job SET last_status=?, updated=? WHERE id=(SELECT job_id FROM batch_run WHERE id=?)"
                     " AND NOT EXISTS (SELECT 1 FROM batch_run WHERE job_id=batch_job.id AND id>?)", (detail, _now(), rid, rid))
    conn.commit()
    return n == 1


def batch_run_get(conn, rid):
    """이력 한 줄, 없으면 None."""
    r = conn.execute("SELECT * FROM batch_run WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def batch_run_said(conn, jid, text, since=""):
    """그 잡의 `since` 뒤 이력에 이 글이 든 줄이 있나."""
    return conn.execute("SELECT 1 FROM batch_run WHERE job_id=? AND at>=? AND instr(detail, ?)>0 LIMIT 1", (jid, since, text)).fetchone() is not None


def batch_run_drop(conn, rid):
    """보내기 앞에 적어 둔 행을 걷는다 — 안 보낸 것이 밝혀졌다."""
    conn.execute("DELETE FROM batch_run WHERE id=?", (rid,))
    conn.commit()


def batch_far_open(conn):
    """작업자의 결과를 기다리는 실행 행(잡의 `key`·`name`·`catalog_key` 를 얹어, 오래된 것부터)."""
    return [dict(r) for r in conn.execute(
        "SELECT br.*, bj.key AS key, bj.name AS name, bj.catalog_key AS catalog_key, bj.repo_key AS repo_key FROM batch_run br"
        " LEFT JOIN batch_job bj ON bj.id = br.job_id"
        " WHERE br.pc<>'' AND br.far_id<>'' AND substr(br.detail, -length(?))=? ORDER BY br.id", (FAR_WAIT, FAR_WAIT))]


def batch_far_done(conn, rid, was, ok, detail, owe="", land=None):
    """기다리던 행을 결과로 고친다 → 고쳤나. 글이 `was` 그대로일 때만이다 — 다른 프로세스가 먼저 고친 것은 안 덮는다. 때(`at`)도 끝을 안 때로
    옮긴다. 관제소 PC 의 줄과 같고, 보낸 때로 두면 그 사이에 나간 브리핑의 어느 창에도 안 든다.

    `owe` 는 알려야 할 글이다. 같은 커밋에 적어 두니, 알리기 전에 회차가 끊겨도 다음 회차가 알린다(`batch_far_owed`). `land` 는
    관제소가 받아서 할 값이고 같은 꼴로 남는다(`batch_far_landing`)."""
    n = conn.execute("UPDATE batch_run SET ok=?, detail=?, at=? WHERE id=? AND detail=?", (1 if ok else 0, detail, _now(), rid, was)).rowcount
    if n == 1 and (owe or land is not None):
        far = conn.execute("SELECT far_id FROM batch_run WHERE id=?", (rid,)).fetchone()[0]
        if owe:
            conn.execute(_SETTING_PUT, (FAR_OWED + far, owe, _now()))
        if land is not None:
            conn.execute(_SETTING_PUT, (FAR_LAND + far, json.dumps(land), _now()))
    conn.commit()
    return n == 1


def batch_far_landing(conn):
    """받아 두고 아직 안 한 값 → `[(부탁의 번호, 값, 그 실행 행)]`. 행이 지워졌으면 빈 사전이다."""
    out = []
    for r in conn.execute("SELECT key, value FROM setting WHERE key>=? AND key<? ORDER BY updated, key", (FAR_LAND, FAR_LAND + "g")).fetchall():
        far = r["key"][len(FAR_LAND):]
        row = conn.execute("SELECT br.*, bj.key AS key, bj.name AS name, bj.catalog_key AS catalog_key FROM batch_run br"
                           " LEFT JOIN batch_job bj ON bj.id = br.job_id WHERE br.far_id=?", (far,)).fetchone()
        out.append((far, json.loads(r["value"]), dict(row) if row else {}))
    return out


def batch_far_landed(conn, far, detail="", owe=""):
    """그 값을 받았다. `detail` 을 주면 받다가 진 것이라 그 줄을 실패로 고치고 알릴 글 `owe` 를 남긴다."""
    n = conn.execute("DELETE FROM setting WHERE key=?", (FAR_LAND + far,)).rowcount
    if n and detail:
        conn.execute("UPDATE batch_run SET ok=0, detail=? WHERE far_id=?", (detail, far))
        conn.execute(_SETTING_PUT, (FAR_OWED + far, owe, _now()))
    conn.commit()


def batch_far_owed(conn):
    """작업자의 실패 가운데 아직 안 알린 것 → `{부탁의 번호: 글}`."""
    return {r["key"][len(FAR_OWED):]: r["value"] for r in conn.execute(
        "SELECT key, value FROM setting WHERE key>=? AND key<? ORDER BY updated, key", (FAR_OWED, FAR_OWED + "g"))}


def batch_far_told(conn, ids):
    """그 번호들의 알림이 나갔다."""
    conn.executemany("DELETE FROM setting WHERE key=?", [(FAR_OWED + i,) for i in ids])
    conn.commit()


def bg_launch_add(conn, bg_id, via="", driver="", pc=""):
    """관제소가 띄운 세션 id 를 원장에 남긴다(멱등). 형식이 아닌 값은 버린다 —
    이 값은 나중에 세션을 **멈추는** 판정에 쓰이므로 경계에서 좁힌다. `driver` 는 띄운 구동기(''=Claude), `pc` 는 뜬 PC(''=관제소 PC)다."""
    if not re.fullmatch(r"[0-9a-f]{8}", bg_id or ""):
        return False
    conn.execute("INSERT OR IGNORE INTO bg_launch(bg_id,at,via,driver,pc) VALUES(?,?,?,?,?)",
                 (bg_id, _now(), via or "", driver or "", _wrote_pc(pc)))
    conn.commit()
    return True


def driver_of_bg(conn, bg_id):
    """발사 원장이 적은 구동기. 원장에 없으면 ''(Claude) — 발사 기록이 세션 행보다 먼저 커밋된다(`dispatch._record_bg_id`)."""
    r = conn.execute("SELECT driver FROM bg_launch WHERE bg_id=?", (bg_id or "",)).fetchone()
    return r["driver"] if r else ""


def drivers_of_bgs(conn, bgs):
    """`driver_of_bg` 를 여러 세션에 한 번에 — {bg: 구동기}, Claude 와 원장에 없는 것은 빠진다."""
    return {r["bg_id"]: r["driver"] for r in conn.execute(
        "SELECT bg_id, driver FROM bg_launch WHERE driver<>'' AND bg_id IN (SELECT value FROM json_each(?))", (json.dumps(list(bgs)),))}


def box_bgs(conn, iid):
    """그 이슈에 붙은 상자 세션(`driver<>''`)의 bg id(이슈 #20643) — 상자에서 가져온 인계문이 어느 이슈의 것인지 여기서만 정한다.
    커밋 제목으로 붙은 행(`origin='commit'`)은 세지 않는다 — 제목은 상자 안에서 지은 글이다."""
    return frozenset(r[0] for r in conn.execute(
        "SELECT bg_id FROM issue_session WHERE issue_id=? AND driver<>'' AND origin<>'commit' AND bg_id<>''", (int(iid),)))


def pc_of_session(conn, sid="", bg="", unknown=""):
    """세션이 사는 PC(이슈 #20676, ''=관제소 PC) — 가장 새 세션 행, 없으면 발사 원장, 거기도 없으면 `unknown`. 아는 것이 하나뿐이어도 된다: `bg` 를 안 주면
    `sid` 의 앞 여덟 글자다(발사 때 전체 번호를 못 구한 행은 `claude_sid` 가 비어 있다)."""
    bg = bg or (sid or "")[:8]
    if not bg:
        return unknown
    r = conn.execute("SELECT pc FROM issue_session WHERE bg_id=? OR (claude_sid<>'' AND claude_sid=?) ORDER BY id DESC LIMIT 1",
                     (bg, sid or "")).fetchone()
    r = r or conn.execute("SELECT pc FROM bg_launch WHERE bg_id=?", (bg,)).fetchone()
    return r["pc"] if r else unknown


PC_WRITTEN = set()      # 이 프로세스가 다른 PC 의 세션을 적은 DB 파일


def _wrote_pc(pc):
    if pc:
        PC_WRITTEN.add(DB_PATH)
    return pc or ""


def any_far_session():
    """세션 행이나 발사 원장에 다른 PC 가 적힌 것이 하나라도 있나(이슈 #20676) — 제 연결로 묻는다. 모두 끝난 것을 보고 뺀 PC 의 것(`pcs_left`)은
    안 센다. DB 가 아직 없으면 거짓이다. 부르는 것은 `sessguard.has_far` 하나이고 답을 기억한다."""
    if dbdoor.side(DB_PATH) != "door" and not os.path.exists(DB_PATH):
        return False
    conn = connect()
    try:
        return any(conn.execute(f"SELECT 1 FROM {t} WHERE pc<>'' AND NOT EXISTS (SELECT 1 FROM setting WHERE key='{PC_LEFT}'||pc AND value>{at}) LIMIT 1").fetchone()
                   for t, at in (("issue_session", "created"), ("bg_launch", "at")))
    finally:
        conn.close()


PC_LEFT = "pc.left."            # `setting` 의 열쇠 머리 — 그 PC 의 세션이 모두 끝난 것을 보고 뺀 때(`pcleave`)


def pcs_left(conn):
    """→ {PC: 그 PC 의 세션이 모두 끝난 것을 보고 뺀 때}. 그 초 앞에 선 회차는 거기서 돌고 있지 않고, 다음 회차가 그 PC 를 기다릴 것도 없다. 같은 이름으로
    다시 더해도 그 앞의 회차에는 그대로 듣는다."""
    return {r[0][len(PC_LEFT):]: r[1] for r in conn.execute("SELECT key, value FROM setting WHERE key>=? AND key<?", (PC_LEFT, PC_LEFT[:-1] + "/"))}


_ASKED = """payload LIKE '%"ask": "%'"""          # 다리로 보낸 일의 값에만 있는 칸 — 글 속의 따옴표는 `\\"` 라 안 걸린다


# 됐다는 답은 왔는데 그 세션이 아직 이슈의 회차가 아닌 띄우기 — 부른 쪽이 `issue_session` 을 적기 전이거나 적기 전에 죽었다. 사람에게 알리고 접은
# 것(`unknown`)과 이슈 없는 띄우기는 뺀다. 머지 수리는 회차가 아니라 `repair` 행으로 선다. 일 정리(`work.prune`)가 값을 비우면 `_ASKED` 가 뺀다
LOOSE_LAUNCH = """(state='done' AND issue_id IS NOT NULL AND kind IN ('launch','session') AND json_valid(result) AND CASE WHEN json_valid(result) THEN
 json_extract(result,'$.unknown') IS NULL AND NOT EXISTS (SELECT 1 FROM issue_session s WHERE s.issue_id=work.issue_id AND s.origin IN ('launch','repair')
 AND s.bg_id=NULLIF(json_extract(work.result,'$.id8'),'')) END)"""


def loose_launches(conn, before):
    """`before` 전에 됐다고 답했는데 회차가 안 선 띄우기(`LOOSE_LAUNCH`)의 일 번호들. 지운 이슈의 것은 세울 데가 없어 뺀다."""
    return [r["id"] for r in conn.execute(f"SELECT id FROM work WHERE executor_id='local' AND updated<? AND issue_id IN (SELECT id FROM issue)"
                                          f" AND {LOOSE_LAUNCH} AND {_ASKED} ORDER BY id", (before,))]


def errands_open(conn, iid, since):
    """이 이슈의 띄우기와 모든 이어 띄우기 가운데 다리로 보냈고 끝을 모르거나(`leased`·`started`·`uncertain`) 회차가 안 섰거나(`loose`) `since` 뒤에 된
    것 → 새것부터 `[{issue_id, kind, state, payload, result, lease_until, loose}]`(값과 결과는 사전). 이어 띄우기 행에는 이슈가 없어 부르는 쪽이
    세션으로 고른다. `iid` 가 None 이면 모든 이슈의 띄우기다 — 목록이 한 번에 읽는다."""
    q = f"SELECT id, issue_id, kind, state, payload, result, lease_until, created, {LOOSE_LAUNCH} AS loose FROM work WHERE {{}} AND " + _ASKED
    going = "state IN ('leased','started','uncertain')"
    mine, who = ("issue_id IS NOT NULL", ()) if iid is None else ("issue_id=?", (int(iid),))
    got = [*conn.execute(q.format(f"{mine} AND kind IN ('launch','session') AND ({going} OR {LOOSE_LAUNCH} OR state='done' AND updated>=?)"), (*who, since)),
           *conn.execute(q.format(f"executor_id='local' AND {going} AND kind='resume'")),
           *conn.execute(q.format("id > (SELECT MAX(id) FROM work) - 500 AND state='done' AND kind='resume' AND updated>=?"), (since,))]
    return [{**dict(r), "payload": json.loads(r["payload"]), "result": json.loads(r["result"] or "{}")}
            for r in sorted(got, key=lambda r: -r["id"])]


def stopped_after(conn, bg, wid):
    """일 `wid` 뒤에 관제소가 그 세션을 멈췄나 — 멈춘 정지만 `done` 이다. 때가 아니라 일의 번호로 견주어, 멈춘 뒤 다시 깨운 것은 안 걸린다(이슈 #20779)."""
    return bool(conn.execute("SELECT 1 FROM work WHERE id>? AND kind='stop' AND state='done' AND json_valid(payload) AND json_extract(payload,'$.bg_id')=? LIMIT 1",
                             (wid, bg)).fetchone())


def pc_moves(conn, pc=None):
    """옮기기 장부의 지금 행들(`back_at` 이 빈 것), `pc` 를 주면 그 PC 의 것."""
    return [dict(r) for r in conn.execute("SELECT * FROM pc_move WHERE back_at=''" + (" AND pc=?" if pc is not None else "") + " ORDER BY id",
                                          () if pc is None else (pc,))]


def pc_move_set(conn, pc, iid, **cells):
    """지금 행의 칸을 고친다(없으면 만든다). 커밋하지 않는다."""
    conn.execute("INSERT INTO pc_move(pc, issue_id) VALUES (?,?) ON CONFLICT(pc, issue_id) WHERE back_at='' DO NOTHING", (pc, int(iid)))
    conn.execute(f"UPDATE pc_move SET {', '.join(k + '=?' for k in cells)} WHERE pc=? AND issue_id=? AND back_at=''", (*cells.values(), pc, int(iid)))


def session_moved(conn, iid, pc, rows, to_pc, now, *, head="", wip="", lost_at="", more="", then=None):
    """이슈 `iid` 의 회차 `rows`(`issue_session` 의 id 들)를 `to_pc` 로 옮겨 갔다고 적고 장부의 행을 닫는다 — 한 커밋이다. 격리 파일을 적은 뒤에만 부른다
    (`pcmove.mark`). 앞서 적은 때는 안 바꾼다. `pc` 에서 뜬 회차가 없으면 거기로 옮겨 왔던 표시의 갈 곳만 바꾼다. `then()` 은 같은 커밋에 드는 나머지 쓰기다."""
    with conn:
        conn.executemany("UPDATE issue_session SET moved_at=?, moved_to=? WHERE id=? AND issue_id=? AND moved_at=''", [(now, to_pc, r, int(iid)) for r in rows])
        if not rows:
            conn.execute("UPDATE issue_session SET moved_to=? WHERE issue_id=? AND moved_at<>'' AND moved_to=?", (to_pc, int(iid), pc))
        pc_move_set(conn, pc, iid, to_pc=to_pc, head=head, wip=wip, done_at=now, lost_at=lost_at, more=more)
        if then:
            then()


def moves_by_issue(conn, iids):
    """`moves_done` 를 여러 이슈에 한 번에 — {이슈: {PC: 때}}, 옮긴 적이 없는 이슈는 빠진다."""
    out = {}
    for i, pc, at in conn.execute("SELECT issue_id, pc, MAX(done_at) FROM pc_move WHERE done_at<>'' AND issue_id IN (SELECT value FROM json_each(?))"
                                  " GROUP BY issue_id, pc", (json.dumps(list(iids)),)):
        out.setdefault(i, {})[pc] = at
    return out


def moves_done(conn, iid):
    """→ {PC: 이슈 `iid` 를 그 PC 에서 마지막으로 옮긴 때}."""
    return dict(conn.execute("SELECT pc, MAX(done_at) FROM pc_move WHERE issue_id=? AND done_at<>'' GROUP BY pc", (int(iid),)).fetchall())


def moved_late(conn, iid, pc, bg, asked):
    """떴는지 모르던 띄우기(`asked` 에 시켰다)가 옮긴 뒤에 뜬 것으로 밝혀졌다 — 그 회차도 옮겨 간 것이다. 커밋한다."""
    done = moves_done(conn, iid).get(pc, "")
    if done and asked <= done:
        with conn:
            conn.execute("UPDATE issue_session SET moved_at=?, moved_to=(SELECT to_pc FROM pc_move WHERE pc=? AND issue_id=? AND done_at=? ORDER BY id DESC LIMIT 1)"
                         " WHERE issue_id=? AND bg_id=? AND moved_at=''", (done, pc, int(iid), done, int(iid), bg))


def moved_bgs(conn, bgs):
    """`bgs` 가운데 옮겨 간 회차인 것."""
    return {r[0] for r in conn.execute("SELECT bg_id FROM issue_session WHERE moved_at<>'' AND bg_id IN (SELECT value FROM json_each(?))", (json.dumps(list(bgs)),))}


def pc_move_follow(conn, old, new):
    """이슈를 팀으로 올렸다 — 옮기기 장부의 행을 새 번호로. 새 번호에 지금 행이 이미 있으면 그것을 둔다. 커밋하지 않는다."""
    conn.execute("UPDATE OR IGNORE pc_move SET issue_id=? WHERE issue_id=?", (int(new), int(old)))


def move_asks(conn, old, new):
    """이슈 `old` 의 띄우기 가운데 다리로 보냈고 끝을 모르거나 회차가 안 선 것(`errands_open` 의 띄우기)을 `new` 의 것으로 → 옮긴 수. 커밋한다."""
    with conn:
        return conn.execute(f"UPDATE work SET issue_id=? WHERE issue_id=? AND kind IN ('launch','session') AND {_ASKED}"
                            f" AND (state IN ('leased','started','uncertain') OR {LOOSE_LAUNCH})", (int(new), int(old))).rowcount


def last_sessions_of_pc(conn, pc, origins, since_iso):
    """그 PC 에서 아직 돌고 있을 수 있는 세션 → `[{bg_id, claude_sid}]` — 이슈마다 가장 새 세션이 그 PC 의 것일 때다. `since_iso` 전에 닫힌
    이슈는 뺀다. 그 PC 의 산 목록을 한 번도 못 읽었을 때만 쓴다(`sessguard._mirrored`)."""
    marks = ",".join("?" * len(origins))
    return [dict(r) for r in conn.execute(
        "SELECT s.bg_id, s.claude_sid FROM issue_session s JOIN issue_task i ON i.id=s.issue_id"
        f" WHERE s.id IN (SELECT MAX(id) FROM issue_session WHERE bg_id<>'' AND origin IN ({marks}) GROUP BY issue_id)"
        " AND s.moved_at='' AND s.pc=? AND (i.state<>'done' OR i.done_at>=?) ORDER BY s.id DESC", (*origins, pc, since_iso))]


def spawning_on(conn, pc, since):
    """그 PC 에 프로세스를 띄우라고 보냈고 그 세션이 다른 기록에 섰는지 아직 모르는 일 → `[(일 번호, 세션의 앞 8자나 빈 글, 끝났나)]`. 이슈 없는 대화도 든다.
    끝난 것은 `since` 뒤에 끝난 것(부른 쪽이 `bg_launch` 를 적기 전이거나 산 목록에 아직 안 보일 수 있다)과 정산이 끝낼 띄우기(`loose_launches`, 때는 안 가린다)다. 진 일은 세션
    번호를 남긴 것만 센다. 지운 이슈의 것은 정산이 안 끝내니 `since` 로만 센다."""
    out = []
    for r in conn.execute(
            "SELECT id, state, json_extract(payload,'$.session_id') AS sid, CASE WHEN json_valid(result) THEN result END AS result FROM work"
            " WHERE kind IN ('launch','session','resume') AND CASE WHEN json_valid(payload) THEN json_extract(payload,'$.pc') END=?"
            " AND (state IN ('leased','started','uncertain') OR state IN ('done','failed') AND updated>=? OR id IN (SELECT value FROM json_each(?)))", (pc, since, json.dumps(loose_launches(conn, "9")))):
        got = json.loads(r["result"] or "{}")
        bg = got.get("id8") or got.get("stray") or (r["sid"] or "")[:8] * (r["state"] != "failed")
        if bg or r["state"] != "failed":
            out.append((r["id"], bg, r["state"] in ("done", "failed")))
    return out


def sessions_started_on(conn, pc, since_iso):
    """`since_iso` 뒤에 그 PC 에서 띄우거나 이어 띄운 세션 → `[{bg_id, claude_sid}]`. 그 PC 의 마지막 산 목록에 아직 없을 수 있는 것이다(`sessguard._late`).
    띄웠는지 모르는 것도 낸다."""
    got = {r["bg_id"]: r["claude_sid"] for r in conn.execute(
        "SELECT bg_id, '' AS claude_sid FROM bg_launch WHERE pc=? AND at>=?"
        " UNION ALL SELECT bg_id, claude_sid FROM issue_session WHERE pc=? AND created>=? AND bg_id<>''", (pc, since_iso) * 2)}
    for r in conn.execute("SELECT kind, state, CASE WHEN kind='resume' THEN payload END AS payload, created FROM work"      # 본문은 읽을 것만
                          " ORDER BY id DESC"):                                 # 새것부터 보다가 그 때에서 멈춘다
        if r["created"] < since_iso:
            break
        if r["kind"] == "resume" and r["state"] in ("leased", "started", "done", "uncertain"):
            p = json.loads(r["payload"])
            if p.get("pc") == pc and p.get("session_id"):
                got[p["session_id"][:8]] = p["session_id"]
    return [{"bg_id": bg, "claude_sid": sid} for bg, sid in got.items()]


def has_driver_launch(conn, driver):
    """발사 원장에 그 구동기로 띄운 세션이 하나라도 있나."""
    return conn.execute("SELECT 1 FROM bg_launch WHERE driver=? LIMIT 1", (driver,)).fetchone() is not None


# 배치 발사 요약의 형식 — `batch.py` 가 이 꼴로 `batch_run.detail` 을 쓰고
# `owned_bg_ids` 가 같은 꼴로 되읽는다. **쓰는 쪽과 읽는 쪽이 같은 상수를 봐야
# 한다**: 요약 문구를 한쪽만 고치면 자동 정리가 배치 세션을 조용히 못 알아보고,
# 그때 증상은 "아무것도 안 정리된다" 라 눈에 안 띈다(테스트가 왕복을 잰다).
LAUNCH_DETAIL_FMT = "세션 {bg} 발사"
# 줄 전체를 앵커한다 — `re.search` 로 두면 발사 **실패** 상세(원격 ssh 출력이
# 그대로 실린다)에 우연히 같은 꼴이 섞여 뜬 적 없는 id 가 owned 로 읽힌다
# (독립 리뷰 2차 Minor). 지금은 무해하지만 판정 입력을 넓게 두지 않는다.
# 수동 표식은 `[수동]` 과 그 변형(`[수동·머지큐]`, 이슈 #240 B2)을 함께 받는다 —
# 머지 큐의 「지금 push」가 남기는 접두를 여기서 못 읽으면 그 세션은 자동
# 정리의 화이트리스트 밖이 되어 영영 안 닫힌다(증상이 조용하다).
_LAUNCH_DETAIL_RE = re.compile(
    r"^(?:\[수동(?:·[^\]\n]+)?\] )?세션 ([0-9a-f]{8}) 발사$", re.MULTILINE)


def launch_bg_id(detail):
    """`batch_run.detail` 에서 발사된 세션 id — 형식 밖이면 빈 문자열.
    `owned_bg_ids` 와 같은 정규식을 쓴다(파서가 둘이면 갈린다)."""
    m = _LAUNCH_DETAIL_RE.search(detail or "")
    return m.group(1) if m else ""


def batch_launched(conn, bg8, keys=None, after=""):
    """그 세션(bg id 앞 8자)을 배치 잡이 띄웠나 — `batch_run.detail` 의 「세션 <bg8> 발사」(`[수동]`·
    `[수동·머지큐]` 접두 포함). `keys` 를 주면 그 잡 키(`batch_job.key`)가 띄운 것만 센다 — 세션 목록 회차
    셈이 남의 이슈에 커밋을 덧붙이기만 하는 잡의 commit 출처 행을 빼는 데 쓴다(이슈 #1031).
    `after` 를 주면 그 시각 뒤의 발사만 센다(이슈가 발사보다 먼저 있었나 — 세션 목록 회차 셈).
    LIKE 로 후보를 좁히고 `launch_bg_id`(같은 정규식)로 확정한다 — 발사 실패 상세에 섞인 꼴은 세지 않는다."""
    if not re.fullmatch(r"[0-9a-f]{8}", bg8 or ""):
        return False
    rows = conn.execute(
        "SELECT r.detail, r.at, j.key FROM batch_run r LEFT JOIN batch_job j ON j.id = r.job_id"
        " WHERE r.detail LIKE '%세션 ' || ? || ' 발사%'", (bg8,))
    return any(launch_bg_id(r["detail"]) == bg8 and (keys is None or r["key"] in keys)
               and str(r["at"] or "")[:19] > str(after or "")[:19] for r in rows)


def catalog_launch_ids(conn, catalog_key, limit=50):
    """카탈로그 잡 하나가 띄운 세션 bg id 집합 — 그 잡의 최근 실행 `limit` 건의 발사 줄에서.
    잡이 없으면 빈 집합. CI 수리 세션이 아직 사는지 재는 자리(`ci_check._repair_waits`, 이슈 #1320)가
    쓴다 — 표를 아는 모듈을 늘리지 않으려 조회는 여기 둔다(`test_only_batch_and_tracker_know_the_tables`)."""
    job = batch_job_by_key(conn, catalog_key)
    if job is None:
        return set()
    ids = (launch_bg_id(r.get("detail") or "")
           for r in batch_runs(conn, limit=limit, job_id=job["id"]))
    return {b for b in ids if b}


def owned_bg_ids(conn, days=7):
    """**관제소를 경유해 뜬** bg id 집합 — 배치 발사분(`batch_run.detail`) +
    이슈 발사분(`issue_session.bg_id`).

    자동 정리(`batch.sweep_finished`)가 끝난 지 15분 뒤에 멈추는 세션이다. 사람이 터미널에서
    직접 `claude --bg` 로 띄운 세션은 여기 안 들어와, 마치고 하루 동안 조용할 때만 멈춘다(이슈 #20055).

    `days` 로 창을 좁히는 이유는 **id 재사용**이다. id8 은 세션 uuid 앞 8자라
    충돌이 원리적으로 가능한데, 이 표들은 발사 이력을 영구 보관한다 — 창이 없으면
    반년 전 배치 세션과 우연히 같은 id 로 뜬 남의 세션이 15분 만에 꺼진다. done 인
    채 며칠씩 남는 세션은 없으니 7일이면 넉넉하다."""
    since = (_dt.datetime.fromisoformat(_now()[:19])
             - _dt.timedelta(days=days)).isoformat(timespec="seconds")
    out = set()
    # ① 원장 — 2026-08-24 이후 모든 발사 경로가 여기 남는다(정본)
    for r in conn.execute("SELECT bg_id FROM bg_launch WHERE at>=?", (since,)):
        out.add(str(r["bg_id"]))
    # ②③ 원장 도입 **전** 이력 — 배치·이슈 두 경로만 남아 있다. 원장이 7일을
    # 채우면 자연히 무의미해지지만, 도입 직후 창에서 이미 뜬 세션을 놓치지
    # 않으려면 함께 읽어야 한다.
    for r in conn.execute("SELECT detail FROM batch_run WHERE at>=?", (since,)):
        m = _LAUNCH_DETAIL_RE.search(r["detail"] or "")
        if m:
            out.add(m.group(1))
    # ③ 이슈 발사분 — **origin='launch' 만이다**. 붙인 세션(attach/commit/
    # inherit)은 관제소가 띄운 것이 아니라 사람이 터미널에서 띄운 것이라
    # 15분 정리에 넣지 않는다(이슈 #378).
    for r in conn.execute(
            "SELECT bg_id FROM issue_session WHERE created>=? AND bg_id<>''"
            " AND origin='launch'", (since,)):
        out.add(str(r["bg_id"]))
    return out


def batch_runs(conn, limit=20, job_id=None, after_id=0):
    """실행 행 — 최신 먼저. `after_id` 를 주면 그 행보다 뒤의 것만(마지막 실패 뒤에 성공이 있었나, 이슈 #2310)."""
    if job_id is None:
        rows = conn.execute(
            "SELECT * FROM batch_run WHERE id>? ORDER BY id DESC LIMIT ?", (after_id, limit))
    else:
        rows = conn.execute(
            "SELECT * FROM batch_run WHERE job_id=? AND id>? ORDER BY id DESC LIMIT ?",
            (job_id, after_id, limit))
    return [dict(r) for r in rows]


def batch_run_failures(conn, since, until):
    """`ok=0` 인 실행을 창 `[since, until)` 안에서, 잡 `key` 를 얹어 돌려준다
    (이슈 #559 — 일일 브리핑 `briefing.py` 의 `batch_failed` 절).

    `batch_run`/`batch_job` 조인을 이 함수 하나로 감춘다 —
    `tests/test_batch_eff_net.py::test_only_batch_and_tracker_know_the_tables`
    가 이 두 표 이름을 아는 모듈을 `batch.py`·`tracker.py` 로만 닫아 두므로,
    새 소비자(briefing.py)는 표를 직접 보지 않고 이 함수를 통해서만 받는다."""
    return [dict(r) for r in conn.execute(
        "SELECT br.at AS at, br.slot AS slot, br.detail AS detail,"
        " bj.key AS key FROM batch_run br"
        " JOIN batch_job bj ON bj.id = br.job_id"
        " WHERE br.ok=0 AND br.at>=? AND br.at<?"
        " ORDER BY br.id DESC", (since, until))]


def batch_run_total(conn, since, until):
    """창 `[since, until)` 안의 실행 수(실패 포함) — 상태 표시줄의 「실패 n / m번」(이슈 #20109)."""
    return conn.execute("SELECT COUNT(*) FROM batch_run WHERE at>=? AND at<?", (since, until)).fetchone()[0]


def batch_last_runs(conn):
    """{잡 id: 그 잡의 **마지막** 실행 행} — 잡 수와 무관하게 질의 한 번.

    잡마다 `batch_runs(limit=1, job_id=…)` 를 도는 길도 있지만 라이브 잡이
    14개라 화면 한 장이 14질의가 된다. 첫 화면은 그 비용을 낼 자리가 아니다.

    `MAX(id)` 와 함께 고른 벌거벗은 칸(`at`·`ok`·`detail`)은 **그 최댓값이
    나온 행의 값**이다 — SQLite 가 보장하는 동작이고(3.7.11+), 다른 DB 로
    옮길 일이 없으므로 서브쿼리 한 겹을 아낀다. `batch_run` 은 append-only 라
    id 가 가장 큰 행이 곧 마지막 실행이다(행이 늘 뿐 지워지지 않는다).

    여러 PC 에서 돈 잡은 마지막 회차의 줄 가운데 가장 나쁜 것이다(`batch_round_worst`, 이슈 #20676) — 그런 잡이 있을 때만 한 번 더 묻는다.
    """
    last = {int(r["job_id"]): dict(r) for r in conn.execute(
        "SELECT job_id, MAX(id) AS id, at, ok, detail, pc, far_id FROM batch_run"
        " GROUP BY job_id")}
    marks = [r["far_id"][:FAR_ROUND] for r in last.values() if r["far_id"]]
    if marks:
        rounds = {}
        for r in conn.execute(f"SELECT job_id, id, at, ok, detail, pc, far_id FROM batch_run WHERE substr(far_id,1,{FAR_ROUND})"
                              f" IN ({','.join('?' * len(marks))}) ORDER BY id DESC", marks):
            rounds.setdefault(int(r["job_id"]), []).append(dict(r))
        last.update({jid: batch_round_worst(rows) for jid, rows in rounds.items()})
    return last


def batch_round_worst(runs):
    """잡 하나의 실행 행(최신 먼저, 비지 않은 것) → 마지막 회차를 말할 행. 진 것, 도는 중, 건너뜀, 성공 차례이고 같으면 새것이다. 그 회차에 무슨 일이
    있었나만 말한다 — 잡이 지금 성한지는 PC 마다의 마지막 결과(`batch_pc_last`)가 정한다."""
    top = runs[0]
    if not top.get("far_id"):
        return top
    mark = top["far_id"][:FAR_ROUND]
    rank = {"wait": 1, "skip": 2, "": 3}
    return min((r for r in runs if r["far_id"][:FAR_ROUND] == mark), key=lambda r: rank[batch_far_idle(r)] if r["ok"] else 0)


def batch_pc_last(conn, jid):
    """그 잡이 PC 마다 마지막으로 낸 결과의 행 — 최신 먼저. 도는 중과 건너뜀은 결과가 아니라 그 앞의 것을 준다."""
    return [dict(r) for r in conn.execute(
        "SELECT pc, MAX(id) AS id, at, ok, detail, far_id FROM batch_run WHERE job_id=? AND NOT (far_id<>'' AND ok=1"
        " AND (substr(detail, -length(?))=? OR instr(detail, ?))) GROUP BY pc ORDER BY id DESC", (jid, FAR_WAIT, FAR_WAIT, FAR_SKIP))]


def batch_recent_failures(conn, since):
    """{잡 id: {"n": `since` 부터의 실패 수, "id"·"at"·"detail"·"pc": 그 가운데 마지막 실패 행, "pcs": PC 마다의 마지막 실패 행(최신 먼저)}} —
    질의 한 번(이슈 #2310 판 2).

    `MAX(id)` 곁의 벌거벗은 칸이 그 행의 값인 것은 위 `batch_last_runs` 와 같다. 실패가 없는 잡은 빠진다."""
    out = {}
    for r in conn.execute("SELECT job_id, COUNT(*) AS n, MAX(id) AS id, at, detail, pc FROM batch_run"
                          " WHERE ok=0 AND at>=? GROUP BY job_id, pc ORDER BY id DESC", (since,)):
        row = {k: r[k] for k in ("id", "at", "detail", "pc")}
        got = out.setdefault(int(r["job_id"]), {"n": 0, **row, "pcs": []})
        got["n"] += r["n"]
        got["pcs"].append(row)
    return out


def project_revs(conn, pid):
    """판본 목록 — 최신 먼저. 최신 판의 brief == project.brief 가 불변식."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM project_rev WHERE project_id=? ORDER BY id DESC",
        (pid,))]


def issues_of_project(conn, pid):
    return [dict(r) for r in conn.execute(
        "SELECT t.* FROM issue_task t JOIN issue_project ip ON ip.issue_id=t.id"
        " WHERE ip.project_id=?" + _ORDER, (pid,))]


def set_issue_projects(conn, iid, pids):
    """이슈의 프로젝트 연결을 **전체 교체**한다(한 트랜잭션). 비십진·존재하지
    않는 pid 가 하나라도 있으면 통째 False — 부분 적용은 화면 체크 상태와 DB 가
    어긋난 채 성공처럼 보이게 만든다(reorder 와 같은 논거). 빈 목록 = 전체 해제."""
    clean = []
    for x in pids:
        s = str(x).strip()
        if not s.isdecimal():
            return False
        clean.append(int(s))
    clean = list(dict.fromkeys(clean))
    for p in clean:
        if conn.execute("SELECT 1 FROM project WHERE id=?",
                        (p,)).fetchone() is None:
            return False
    conn.execute("DELETE FROM issue_project WHERE issue_id=?", (iid,))
    conn.executemany(
        "INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)",
        [(iid, p) for p in clean])
    # 연결이 풀린 프로젝트의 마일스톤 연결은 함께 걷는다(이슈 #36 불변식) —
    # 남겨 두면 그 프로젝트와 무관해진 이슈가 마일스톤 잔여 건수에 계속 잡힌다.
    conn.execute(
        "DELETE FROM issue_milestone WHERE issue_id=? AND milestone_id IN"
        " (SELECT m.id FROM project_milestone m WHERE m.project_id NOT IN"
        "  (SELECT project_id FROM issue_project WHERE issue_id=?))",
        (iid, iid))
    conn.commit()
    return True


def projects_of_issue(conn, iid):
    return [dict(r) for r in conn.execute(
        "SELECT p.* FROM project p JOIN issue_project ip ON ip.project_id=p.id"
        " WHERE ip.issue_id=? ORDER BY p.name", (iid,))]


def _valid_date(s):
    try:
        _dt.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def milestone_add(conn, pid, label, due, start=None):
    """일정 한 건 — label·due(ISO 날짜) 필수, start 선택. 검증 실패·없는
    프로젝트면 None. '약속관리'도 이 테이블이다(프로젝트 수준 약속 = 일정,
    2026-08-14 사용자 결정 — 별도 개체를 만들지 않는다)."""
    label = (label or "").strip()
    due = (due or "").strip()
    start = (start or "").strip() or None
    if (not label or not _valid_date(due)
            or (start is not None and not _valid_date(start))):
        return None
    if milestone_dates_error(start, due):
        return None       # 시작 < 마감(이슈 #780 D13) — 드래그·동시 설정과 같은 자
    if conn.execute("SELECT 1 FROM project WHERE id=?",
                    (pid,)).fetchone() is None:
        return None
    cur = conn.execute(
        "INSERT INTO project_milestone(project_id,label,start,due)"
        " VALUES(?,?,?,?)", (pid, label, start, due))
    conn.commit()
    return cur.lastrowid


def milestone_delete(conn, pid, mid):
    cur = conn.execute(
        "DELETE FROM project_milestone WHERE id=? AND project_id=?", (mid, pid))
    # 딸린 이슈 연결도 같이(이슈 #36). **첫 DELETE 가 실제로 지웠을 때만**
    # 건다(리뷰 C1, 재현됨): 이 함수는 project_id 로 소유권을 검사하는데,
    # 가드 없는 무조건 DELETE 는 짝이 어긋난 제출(pid=A, mid=B 소유)에서
    # False("안 지웠다")를 반환하면서 **B 의 살아 있는 마일스톤 연결을
    # 전멸**시킨다. 첫 줄에 소유권 가드를 둔 것 자체가 어긋난 제출이 온다는
    # 전제이고, 이 줄이 그 전제를 뒤에서 깼다.
    if cur.rowcount:
        conn.execute("DELETE FROM issue_milestone WHERE milestone_id=?", (mid,))
    conn.commit()
    return cur.rowcount > 0


MIN_YEAR, MAX_YEAR = 2000, 2100   # 절대 날짜 갈래의 상한 — 아래 주석


def norm_iso_date(s):
    """'YYYY-MM-DD' 정규화 — 형식 밖·빈 값·달력 밖·연도 범위 밖은 None.

    간트 **마감 놓기**(이슈 #141)·달력 끌기·날짜 폼의 서버쪽 계약 — 화면이 고른
    **절대 날짜**를 받는다(상대 이동량 delta 계약은 로드맵과 함께 걷혔다, #2348 판 3).
    `date.fromisoformat` 은 '2026-02-30' 같은 달력 밖 날짜도 거절하므로
    형식 검사와 실재 검사가 한 번에 끝난다.

    연도 상한을 두는 이유: 이 엔드포인트는
    fetch 계약이라 **화면 밖에서 오는 POST 를 전제한다**. '9999-12-31' 이
    들어가면 그대로 저장돼 이후 D-day·좌표 계산으로 흘러간다(독립 리뷰 I5)."""
    try:
        d = _dt.date.fromisoformat((s or "").strip())
    except (ValueError, AttributeError, TypeError):
        return None
    return d.isoformat() if MIN_YEAR <= d.year <= MAX_YEAR else None


def milestone_set_date(conn, pid, mid, field, date_raw):
    """마일스톤 마감을 **절대 날짜**로 저장(이슈 #148 달력 드래그).

    화면이 드롭한 **칸의 날짜**를 그대로 받는다 — 달력은 칸이 곧 날짜라 뺄 좌표가 없다.
    `issues.handle_date` 의 date 갈래와 같은 태도이고, 검사도 같은 자
    (`norm_iso_date`)를 쓴다.

    **`due` 만 받는다.** `span`(막대 통째 이동)은 옛 로드맵의 delta 갈래에만 있었고
    그 계약째 걷혔다(#2348 판 3) — 달력은 마일스톤을 마감 ◆ 한 칸으로만 그리므로
    '막대를 옮긴다'는 뜻을 화면에서 표현할 수가 없고, 표현 못 하는 동작을 서버에만
    열어 두면 그 갈래는 아무도 안 밟는 채로 낡는다.

    소유권은 `project_id` 로 검사하고 SELECT·UPDATE 두 겹에 건다 —
    `milestone_delete` 의 C1(가드 뒤 무조건 쓰기)에서 배운 자리다. 값이 같으면
    쓰기 없이 True(멱등)."""
    if field != "due":
        return False
    due = norm_iso_date(date_raw)
    if due is None:
        return False
    row = conn.execute(
        "SELECT * FROM project_milestone WHERE id=? AND project_id=?",
        (mid, pid)).fetchone()
    if row is None:
        return False
    if row["due"] == due:
        return True
    # `milestone_add` 가 요구하는 `start < due` 불변식은 드래그도 못 깬다
    # (추가 경로와 같은 규칙 — 두 경로가 다른 답을 내면 안 된다).
    if row["start"] and row["start"] >= due:
        return False
    conn.execute("UPDATE project_milestone SET due=? WHERE id=? AND project_id=?",
                 (due, row["id"], pid))
    conn.commit()
    return True


# 마일스톤 날짜 짝의 순서 규칙(이슈 #780 D13) — 처리기가 이 값으로 400 을 가른다.
MS_ORDER_ERR = "시작일은 마감일보다 앞이어야 한다"


def milestone_dates_error(start, due):
    """마일스톤 날짜 짝의 검증 — 통과면 "", 아니면 사람이 읽는 이유(이슈 #780 spec 3e).

    `milestone_set_date` 가 지키는 `start < due` 불변식을 추가 경로와
    동시 설정 경로도 같은 자로 잰다. 같은 날은 거절한다. 시작일은 비어도 된다."""
    d = norm_iso_date(due)
    if d is None:
        return "마감일이 날짜 형식이 아니다"
    s = (start or "").strip()
    if not s:
        return ""
    s2 = norm_iso_date(s)
    if s2 is None:
        return "시작일이 날짜 형식이 아니다"
    return MS_ORDER_ERR if s2 >= d else ""


def milestone_set_dates(conn, pid, mid, start, due):
    """시작·마감을 한 번에 바꾼다(이슈 #780 spec 3e, 입력칸 폼). 시작을 비우면 NULL.

    검증은 호출자가 `milestone_dates_error` 로 먼저 해 이유를 낸다. 여기서도 한 번 더
    걸러 불변식이 경로마다 갈리지 않게 한다. 소유권은 `project_id` 로 SELECT·UPDATE
    두 겹에 건다(`milestone_set_date` 와 같다)."""
    if milestone_dates_error(start, due):
        return False
    d = norm_iso_date(due)
    s = norm_iso_date(start) if (start or "").strip() else None
    row = conn.execute("SELECT id FROM project_milestone WHERE id=? AND project_id=?",
                       (mid, pid)).fetchone()
    if row is None:
        return False
    conn.execute("UPDATE project_milestone SET start=?, due=? WHERE id=? AND project_id=?",
                 (s, d, mid, pid))
    conn.commit()
    return True


def milestones(conn, pid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM project_milestone WHERE project_id=?"
        " ORDER BY due, id", (pid,))]


def milestones_in_window(conn, start, end):
    """창 안(반열림 [start, end))에 마감이 있는 마일스톤 — **active 프로젝트만**
    (이슈 #148 달력). 닫힌 프로젝트의 일정을 달력에
    세우면 지난 계획이 앞을 가린다.

    ISO 문자열은 사전순이 곧 날짜순이라 문자열 비교로 자른다. 빈 값은
    NULLIF 로 뺀다(폼 경유 값이 '' 로 남는 경로 방어). **이 NULLIF 는 변이 주입이 못 재는 방어다**: 빈 문자열은
    `m.due>=start` 비교에서 이미 떨어지므로 지워도 결과가 같다. 겹쳐 두는
    이유는 창의 한쪽 끝이 열린 호출이 나중에 생겼을 때 조용히 빈 값을 통과시키지
    않기 위해서다 — 재지 못하는 방어라는 사실을 여기 적어 둔다(2026-08-21 실측)."""
    return [dict(r) for r in conn.execute(
        "SELECT m.*, p.key AS project_key, p.name AS project_name"
        " FROM project_milestone m JOIN project p ON p.id=m.project_id"
        " WHERE p.state='active' AND NULLIF(m.due,'') IS NOT NULL"
        " AND m.due>=? AND m.due<? ORDER BY m.due, m.id", (start, end))]


def milestone_open_counts(conn, pid, *, exclude_archived=False):
    """{마일스톤 id: 미완료 연결 이슈 수}(이슈 #36). **연결이 하나라도 있으면
    키가 남는다 — 전부 완료면 값이 0 이다.**

    `state<>'done'` 을 WHERE 에 두면(1차판) 다 끝낸 마일스톤이 결과에서 통째로
    빠져, 호출자의 `if n:` 이 그것을 '아직 아무것도 안 엮음'과 똑같이 그린다
    (독립 리뷰 I1, 재현됨). spec 결정 5 가 구분하라고 못 박은 두 상태라
    집계에서 갈라 둔다 — 호출자는 `is not None` 으로 읽는다.

    이슈 행과 join 하므로 지워진 이슈의 고아 연결은 세지 않는다 —
    `issue_task` 뷰라 조각의 고아 연결도 같은 이유로 안 센다(코드리뷰
    공급 스윕 — 안 그러면 화면 숫자가 그 아래 실제 행 목록보다 부풀어
    보인다).

    `exclude_archived` 는 **호출자마다 다르다**(이슈 #712 · 3라운드 리뷰).
    목록에서 보관분을 이미 뺀 화면은 이 숫자도 같이 빼야 한다(옛 로드맵이 그랬다 —
    #2348 판 3 로 걷혔다) — 안 그러면 한 카드가 「미완 1건 / 잔여 2건」이라고 두 말을 하고,
    사람은 화면 어디에도 없는 한 건을 찾아 헤맨다. 프로젝트 상세는
    목록을 안 거르므로 기본값(안 뺀다) 그대로다: **숫자는 그 화면의 목록과
    같은 기준이어야 하고, 기준은 화면마다 다를 수 있다.**

    보관분을 빼도 **키는 남는다** — `WHERE` 가 아니라 `CASE` 안에서 빼기
    때문이다. 위 문단이 지킨 계약("전부 완료면 값이 0")과 같은 이유다."""
    if exclude_archived:
        arch, arch_day = archive_visible()
        case = ("SUM(CASE WHEN i.state<>'done' AND (i.archived_until IS NULL"
                " OR i.archived_until<=?) THEN 1 ELSE 0 END) AS n")
        args = (arch_day, pid)
        del arch
    else:
        case = "SUM(CASE WHEN i.state<>'done' THEN 1 ELSE 0 END) AS n"
        args = (pid,)
    return {r["mid"]: r["n"] for r in conn.execute(
        "SELECT im.milestone_id AS mid, " + case +
        " FROM issue_milestone im"
        " JOIN project_milestone m ON m.id=im.milestone_id"
        " JOIN issue_task i ON i.id=im.issue_id"
        " WHERE m.project_id=?"
        " GROUP BY im.milestone_id", args)}


def milestones_of_issue(conn, iid):
    """이슈에 연결된 마일스톤 — 프로젝트 이름·key 를 함께 낸다(화면이 어느
    프로젝트의 일정인지 말해야 한다). 날짜순."""
    return [dict(r) for r in conn.execute(
        "SELECT m.*, p.name AS project_name, p.key AS project_key"
        " FROM project_milestone m"
        " JOIN issue_milestone im ON im.milestone_id=m.id"
        " JOIN project p ON p.id=m.project_id"
        " WHERE im.issue_id=? ORDER BY m.due, m.id", (iid,))]


def milestones_for_issue_form(conn, iid):
    """이슈 편집 폼이 고를 수 있는 마일스톤 — **연결된 프로젝트의 것만**
    (불변식). 프로젝트 이름·마감순."""
    return [dict(r) for r in conn.execute(
        "SELECT m.*, p.name AS project_name, p.key AS project_key"
        " FROM project_milestone m"
        " JOIN project p ON p.id=m.project_id"
        " JOIN issue_project ip ON ip.project_id=m.project_id"
        " WHERE ip.issue_id=? ORDER BY p.name, m.due, m.id", (iid,))]


def set_issue_milestones(conn, iid, mids):
    """이슈의 마일스톤 연결 **전체 교체**(set_issue_projects 와 같은 계약).
    비십진·없는 마일스톤·**이슈에 연결 안 된 프로젝트의 마일스톤**이 하나라도
    있으면 통째 False — 부분 적용은 화면과 DB 가 어긋난 채 성공으로 보인다.
    빈 목록 = 전체 해제."""
    clean = []
    for x in mids:
        s = str(x).strip()
        if not s.isdecimal():
            return False
        clean.append(int(s))
    clean = list(dict.fromkeys(clean))
    for m in clean:
        if conn.execute(
                "SELECT 1 FROM project_milestone m"
                " JOIN issue_project ip ON ip.project_id=m.project_id"
                " WHERE m.id=? AND ip.issue_id=?", (m, iid)).fetchone() is None:
            return False
    conn.execute("DELETE FROM issue_milestone WHERE issue_id=?", (iid,))
    conn.executemany(
        "INSERT INTO issue_milestone(issue_id, milestone_id) VALUES(?,?)",
        [(iid, m) for m in clean])
    conn.commit()
    return True


def person_add(conn, pid, name, role=""):
    """담당·이해관계자 한 명 — 이름 필수. 같은 이름 중복 추가는 막지 않는다
    (역할이 다를 수 있다 — 개인 도구 규모)."""
    name = (name or "").strip()
    if not name:
        return None
    if conn.execute("SELECT 1 FROM project WHERE id=?",
                    (pid,)).fetchone() is None:
        return None
    cur = conn.execute(
        "INSERT INTO project_person(project_id,name,role) VALUES(?,?,?)",
        (pid, name, (role or "").strip()))
    conn.commit()
    return cur.lastrowid


def person_delete(conn, pid, rid):
    cur = conn.execute(
        "DELETE FROM project_person WHERE id=? AND project_id=?", (rid, pid))
    conn.commit()
    return cur.rowcount > 0


def persons(conn, pid):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM project_person WHERE project_id=? ORDER BY id", (pid,))]


def promised_issues_of_project(conn, pid):
    """약속 롤업 — 연결 이슈 중 promised 있는 미완료, 날짜순."""
    return [dict(r) for r in conn.execute(
        "SELECT t.* FROM issue_task t JOIN issue_project ip ON ip.issue_id=t.id"
        " WHERE ip.project_id=? AND t.state<>'done'"
        " AND t.promised IS NOT NULL ORDER BY t.promised, t.id",
        (pid,))]


def project_delete(conn, pid):
    """프로젝트와 딸린 것 전부 — 판본 이력·일정·담당자·이슈 연결(join)을 한
    트랜잭션으로 지운다. **이슈 행은 남긴다**(연결만 풀림 — 이슈는 프로젝트의
    소유물이 아니다). 1차 spec 은 고아 연결 때문에 삭제를 안 뒀지만, 2차에서
    연결이 join 으로 옮겨져 고아가 생길 자리가 없어졌다(3차 사용자 요청).

    복구 수단은 없다 — 호출자(화면)가 confirm 을 세운다. 보관하고 싶으면
    삭제가 아니라 state='done' 이다."""
    # 마일스톤 행보다 먼저 그 마일스톤에 달린 이슈 연결을 걷는다(이슈 #36) —
    # 순서를 뒤집으면 대상 id 를 못 찾아 고아가 남는다.
    conn.execute(
        "DELETE FROM issue_milestone WHERE milestone_id IN"
        " (SELECT id FROM project_milestone WHERE project_id=?)", (pid,))
    # 첨부 **행**(이슈 #240 1항)도 함께 — 파일은 호출자(projects.handle_delete
    # → project_file.delete_all_files)가 지운다(이슈 delete 와 같은 분업).
    for table, col in (("project_rev", "project_id"),
                       ("project_milestone", "project_id"),
                       ("project_person", "project_id"),
                       ("project_file", "project_id"),
                       ("issue_project", "project_id")):
        conn.execute(f"DELETE FROM {table} WHERE {col}=?", (pid,))
    # 고객 연결(이슈 #20796) — key 로 매여 있어 남기면 같은 key 로 다시 만든 프로젝트가 옛 고객을 물려받는다. 행보다 먼저.
    conn.execute("DELETE FROM customer_fix WHERE kind='project' AND key IN (SELECT key FROM project WHERE id=?)", (pid,))
    cur = conn.execute("DELETE FROM project WHERE id=?", (pid,))
    conn.commit()
    return cur.rowcount > 0


def make_next(conn, iid):
    """[다음으로](이슈 #35) — 전역 rank 최상위(MIN-1, 아무도 없으면 1)를 부여해
    정본 정렬(_ORDER)의 맨 앞에 세운다. 음수 허용 — 다음 드래그 저장(reorder)이
    1..N 으로 정규화한다(사슬 자식·done 시작점은 드래그 대상 밖이라 음수가
    남을 수 있는데, 무해 잔류로 수용). done·hold·부재는 False: 「다음」 도출이
    건너뛰는 상태에 지정을 허용하면 "눌렀는데 안 바뀌는" 화면이 된다(spec).

    사슬 자식이면 **같은 rank 를 시작점(root)에도 부여**한다(독립 리뷰 I1) —
    /issues 접힌 목록은 root 의 rank 로 정렬(collapse_chains)이라 자식에만
    주면 「다음」만 바뀌고 /issues 순서는 그대로인 어긋남이 된다(옛 로드맵에서 났다).
    비접힘 정렬(_ORDER)의 동순위 tie 는 id DESC 라 자식이 root 보다 앞선다.
    `updated` 는 건드리지 않는다 — reorder 와 같은 이유(4주+ 정체 판정 오염)."""
    row = conn.execute("SELECT state FROM issue WHERE id=?", (iid,)).fetchone()
    if row is None or row["state"] not in ("open", "doing"):
        return False
    m = conn.execute("SELECT MIN(rank) AS m FROM issue_task").fetchone()["m"]
    rank = 1 if m is None else m - 1
    ids = {iid, chain_root_id(conn, iid)}
    conn.executemany("UPDATE issue SET rank=? WHERE id=?",
                     [(rank, i) for i in sorted(ids)])
    conn.commit()
    return True


def dated_issues_between(conn, start, end):
    """창 안에 마감 또는 약속이 있는 **미완료** 이슈(이슈 #148 달력).

    달력엔 프로젝트 레인이 없다 — 프로젝트에 안 매인
    이슈까지 한 번에 걷어야 한다. 한 이슈가 두 날짜(약속·마감)를 가질 수 있고
    그중 하나만 창 안일 수 있으므로 OR 로 고른다(칸에 놓는 쪽이 다시 거른다).

    완료를 빼는 것은 화면 규칙이 아니라 **조회 규칙**이다 — 화면이 안 그릴 것을
    실어 나르면 "이 창 N건" 같은 집계가 조용히 갈린다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done'"
        " AND ((NULLIF(due,'') IS NOT NULL AND due>=? AND due<?)"
        "  OR (NULLIF(promised,'') IS NOT NULL AND promised>=? AND promised<?))"
        # 보관분은 달력에 안 선다(이슈 #712 · 머지 전 리뷰 I2). 브리핑이
        # 이미 "마감이 지났어도 그 날짜까지 안 보기로 정한 것"이라 접는데,
        # 달력만 그대로 두면 같은 사실을 화면마다 다르게 말한다.
        + _arch_clause() + _ORDER, (start, end, start, end, today_str()))]


def calendar_issue_rows(conn, start, end, today):
    """달력이 한 창에 그려야 하는 이슈 전부(이슈 #148 단계 2).

    `dated_issues_between` 과 **범위가 다르다** — 셋을 합집합으로 걷는다:
      ① 창 안에 마감·약속이 있는 미완료(기존 범위)
      ② **기한이 지난 미완료** — 창 밖이어도 오늘 칸에 서야 한다(롤오버)
      ③ **창 안에 완료된 것** — `done_at` 칸에 취소선으로 남는다

    ②·③ 이 기존 조회에 없어서, 그 함수를 그대로 쓰면 §날짜 셋이 화면에
    안 나타난다. 완료를 빼는 것이 조회 규칙이던 자리를 여기서 뒤집는다.

    **②(롤오버) 절은 오늘이 창 안일 때만 붙인다.** 롤오버 마커는
    `cal_source.issue_marks` 가 **오늘 칸에만** 세운다 — 오늘이 창 밖이면
    그 칸 자체가 없어 마커가 원리적으로 그려질 자리가 없다. 그런데도 절을
    무조건 붙이면 몇 달을 앞뒤로 넘길 때마다 매 렌더가 밀린 이슈 전체
    백로그를 훑는다(#148 리뷰 — 화면에 안 나타날 행을 실어 나르면
    "이 창 N건" 집계가 조용히 갈린다는 `dated_issues_between` 의 경고를
    이 조회가 다시 어겼었다). **자르는 건 조회 여부이지 밀린 개수가
    아니다** — spec 은 오늘 칸이 밀린 것 전부를 보이고 스크롤한다고 못박아
    뒀으므로, 오늘이 창 안일 때는 이 절이 여전히 상한 없이 전부 건다."""
    today_in_window = start <= today < end
    where = ["(state<>'done' AND ("
             "  (NULLIF(due,'') IS NOT NULL AND due>=? AND due<?)"
             "  OR (NULLIF(promised,'') IS NOT NULL AND promised>=? AND promised<?)"
             "  OR (NULLIF(today_on,'') IS NOT NULL AND today_on>=? AND today_on<?)"]
    params = [start, end, start, end, start, end]
    if today_in_window:
        where[0] += ("  OR (NULLIF(due,'') IS NOT NULL AND due<?)"
                     "  OR (NULLIF(due,'') IS NULL AND NULLIF(today_on,'')"
                     "      IS NOT NULL AND today_on<?)")
        params += [today, today]
    # 보관분 제외는 **미완료 갈래 안에만** 넣는다(재리뷰 Minor). 바깥에
    # 붙이면 아래 완료 갈래까지 가리는데, 취소선으로 남는 완료 표시는
    # 「과거 통계는 안 가린다」(`_flow`·`_closed_in_window`·주간보고)와 같은
    # 편이다 — 보관은 앞일을 미루는 것이지 지난 일을 지우는 것이 아니다.
    # `today` 를 넘긴다: 이 함수는 이미 그 값을 쥐고 있고, 안 넘기면
    # `archive_visible` 이 벽시계를 읽어 가짜-오늘 테스트가 이 절만 못 민다.
    _arch, _arch_day = archive_visible(today)
    where[0] += ")" + _arch + ")"
    params += [_arch_day]
    where.append("(state='done' AND NULLIF(done_at,'') IS NOT NULL"
                 " AND done_at>=? AND done_at<?)")
    params += [start, end]
    # 보관분 제외(이슈 #712 · 머지 전 리뷰 I2). **괄호가 요점이다** — 위
    # `where` 는 `(A) OR (B)` 라, 절을 그냥 이어 붙이면 `AND` 가 `OR` 보다
    # 세서 B 에만 걸린다(= 미완료 갈래는 그대로 샌다). 특히 롤오버 절이
    # 위험했다: 기한 지난 보관분이 **보관 기간 내내 매일** 오늘 칸에 섰다.
    sql = "SELECT * FROM issue_task WHERE " + " OR ".join(where) + _ORDER
    return [dict(r) for r in conn.execute(sql, params)]


def undated_open_issues(conn, limit=12):
    """**아직 날짜가 없는** 미완료 이슈 — 달력의 '미지정' 트레이 몫(이슈 #148).

    이 판의 뿌리가 되는 요구가 "드래그로 달력에 **올려놓는** 형태"(#130)다.
    이미 날짜가 있는 블록을 옮기는 것만으로는 그 동작을 못 한다 — 값이 없는
    이슈는 칸에 설 자리가 없어 끌 대상 자체가 없다. 그래서 칸 밖에 한 줄을
    두고 거기서 끌어 올린다(`/plan` 이 같은 자리를 '유령 ○' 로 푼 것과 같은
    필요, 다른 화면 어휘).

    정렬은 `_ORDER`(손순서 rank 우선)라 **다음에 할 것이 앞에 온다** — 날짜를
    정할 차례인 이슈가 곧 그것들이다. 상한을 두는 이유는 화면이 아니라 조작이다:
    트레이가 길면 끌어 올릴 칸이 화면 밖으로 밀린다. 잘린 건수는 호출부가
    말한다(조용한 절단 금지)."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done'"
        " AND NULLIF(due,'') IS NULL"
        + _arch_clause() + _ORDER + " LIMIT ?", (today_str(), limit))]


def undated_open_count(conn):
    """트레이가 잘라 낸 뒤에도 "몇 건이 남았나"를 말하려면 전체 수가 필요하다."""
    return conn.execute(
        # 목록(`undated_open_issues`)과 **같이** 가린다 — 하나만 가리면
        # "몇 건 남았나"가 트레이에 실제로 선 줄 수와 어긋난다.
        "SELECT COUNT(*) AS n FROM issue_task WHERE state<>'done'"
        " AND NULLIF(due,'') IS NULL"
        + _arch_clause(), (today_str(),)).fetchone()["n"]


# ── 인계 잠금·조정자(이슈 #841) ─────────────────────────────────────────

LEASE_KINDS = ("relay", "continue", "coord", "force")   # force — 새 세션으로 넘어가기(이슈 #20300)
_LEASE_MARKS = ("stop_sent_at", "alerted_at", "closed_at")
# 조각 사건 종류(`coord.EVENT_LABEL` 이 같은 키로 이름을 붙인다) — `finding` 은 조정 이슈 로그의
# `[조각 #N 발견]` 줄이고(`issues.handle_log`), `stall` 은 머지됐는데 열린 채 산 세션이 없는 조각을 tick.py
# 5분 점검이 남긴 것이다(`coord.check_stalled`, 이슈 #883). `release` 는 아침 「위임대기 풀기」가 자가 승인 조각의
# 띄움 막기 표식을 뗐을 때다(`disposition.release`, 이슈 #1963). 이 밖의 종류는 `coord_event_add` 가 거절한다.
COORD_EVENT_KINDS = ("close", "merge", "merge_fail", "decision", "finding", "stall", "release")
# 콘솔이 사건을 선점한 채 죽으면 그 행은 영영 안 나간다 — 이만큼 묵은 선점은 푼 것으로 본다.
COORD_CLAIM_STALE_MIN = 10


def lease_add(conn, iid, kind, old_bg, new_bg):
    """인계 잠금 한 행 — id. 새 세대 발사에 성공한 뒤에만 부른다(spec 9.3)."""
    if kind not in LEASE_KINDS:
        raise ValueError(f"잠금 종류가 아니다: {kind!r}")
    cur = conn.execute(
        "INSERT INTO session_lease(issue_id,kind,old_bg,new_bg,started)"
        " VALUES(?,?,?,?,?)", (int(iid), kind, old_bg or "", new_bg or "", _now()))
    conn.commit()
    return cur.lastrowid


def lease_blank_drop(conn, old_bg):
    """`old_bg` 가 허가 때 새 세대를 비워 둔 열린 잠금을 없앤다 — 새 세대를 적은 잠금이 그 자리를 이었거나, 못 띄우고 허가를 다시 묻는다. 넘긴 적이 없으니
    기록도 안 남긴다."""
    conn.execute("DELETE FROM session_lease WHERE old_bg=? AND new_bg='' AND kind='relay' AND closed_at IS NULL", (old_bg,))
    conn.commit()


def leases_open(conn, iid=None):
    """열린 잠금 — 오래된 것부터. iid 가 있으면 그 이슈 것만."""
    sql, args = "SELECT * FROM session_lease WHERE closed_at IS NULL", ()
    if iid is not None:
        sql, args = sql + " AND issue_id=?", (int(iid),)
    return [dict(r) for r in conn.execute(sql + " ORDER BY id", args)]


def leases_of(conn, iid):
    """그 이슈의 인계 잠금(relay·continue·force) — 닫힌 것까지, 오래된 것부터. 대화 면이 회차 사이 이음매를 「인계」로
    가르는 근거다(이슈 #2245 설계 6.3) — continue 로 뜬 새 세대는 origin 이 launch 라 잠금만 그 사실을 안다. force 는
    사람이 대화 면에서 강제로 넘긴 세대다(이슈 #20300)."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM session_lease WHERE issue_id=? AND kind IN ('relay','continue','force') ORDER BY id",
        (int(iid),))]


def leases_by_issue(conn, iids):
    """`leases_of` 를 여러 이슈에 한 번에 — {이슈: [행]}, 인계가 없는 이슈는 빠진다."""
    out = {}
    for r in conn.execute("SELECT * FROM session_lease WHERE kind IN ('relay','continue','force') AND issue_id IN"
                          " (SELECT value FROM json_each(?)) ORDER BY id", (json.dumps(list(iids)),)):
        out.setdefault(r["issue_id"], []).append(dict(r))
    return out


def lease_handed_off(conn, iid, to=None, leases=None):
    """이슈 iid 의 닫힌 인계 잠금(relay·continue·force)에서 넘겨준 옛 세대 bg 집합(이슈 #1384) — 인계로 일을 이미
    넘긴 세대라, 다시 살아나도 그 이슈에 일할 몫이 없다. 조정자 세대 교체(`coord`)는 세지 않는다. 닫힌 사유는
    가르지 않는다 — 「새 세대가 살아 있지 않아」 닫힌 잠금의 옛 세대도 든다. 그 세대를 정지하는 것은 새 세대가
    살아서 인계를 부를 때뿐이라, 그때는 쉬는 옛 세대에 일할 몫이 없다. 새 세대가 끝내 안 적힌 잠금은 넘긴 것이 아니라 안 센다. `to`(bg 묶음)를 주면 넘겨받은 새 세대가 거기 있는 것만이다.
    `leases` 는 이미 읽은 `leases_of` 의 값이다."""
    if leases is not None:
        return {str(r["old_bg"]) for r in leases if r["closed_at"] is not None and r["old_bg"] and (r["new_bg"] if to is None else r["new_bg"] in to)}
    return {str(r["old_bg"]) for r in conn.execute(
        "SELECT old_bg,new_bg FROM session_lease WHERE issue_id=? AND closed_at IS NOT NULL"
        " AND kind IN ('relay','continue','force') AND old_bg<>''", (int(iid),)) if (r["new_bg"] if to is None else r["new_bg"] in to)}


def repair_line(conn, iid, rows, leases=None):
    """이슈 iid 의 세션 행 `rows` 가운데 머지 수리 세션과 그것에서 인계(relay·force)로 이어진 세대의 bg 집합(이슈 #20676). 새 세대의 행은
    `inherit` 라 계보는 인계 잠금이 안다. `continue` 는 그 이슈의 다음 판이라 안 따라간다. 수리 행이 없으면 SQL 이 없다.
    `leases` 는 이미 읽은 `leases_of` 의 값이다."""
    line = {r["bg_id"] for r in rows if r["origin"] == "repair"}
    if line:
        for l in leases_of(conn, iid) if leases is None else leases:          # 오래된 것부터 — 거듭 넘긴 것도 한 번에 따라간다
            if l["kind"] != "continue" and l["old_bg"] in line and l["new_bg"]:
                line.add(l["new_bg"])
    return line


def lease_mark(conn, lid, field, at=None):
    """잠금의 시각 칸 하나를 **처음 한 번만** 찍는다 — 찍었으면 True. 정지 보내기와
    사람 알림이 5분 점검마다 되풀이되지 않게 하는 문턱이다. `at` 은 찍을 시각(기본은
    지금)이다 — 정지를 보낸 시각(`stop_sent_at`)이 알림 시점을 가르는 입력이라, 시계를
    주입하는 호출자(`sessguard.resolve_leases` 의 `now`)가 나이 계산과 같은 시계로 찍는다."""
    if field not in _LEASE_MARKS:
        raise ValueError(f"잠금 칸이 아니다: {field!r}")
    cur = conn.execute(
        f"UPDATE session_lease SET {field}=? WHERE id=? AND {field} IS NULL",
        (at or _now(), int(lid)))
    conn.commit()
    return cur.rowcount > 0


def lease_mark_old(conn, old_bg, field, at=None):
    """옛 세대 `old_bg` 의 **열린 잠금 전부**에 정지·알림 칸 하나를 처음 한 번만 찍는다 — 하나라도
    찍었으면 True. 정지와 알림은 잠금이 아니라 옛 세대에 가는 것이다 — 조정자 세대 교체는 열린 조정
    이슈마다 잠금을 남겨 옛 세대 하나가 잠금을 여럿 쥔다(이슈 #841 spec 9.4). 한 문장 UPDATE 라 동시에
    도는 두 정리(tick.py 5분 점검·`check_start`) 가운데 한쪽만 True 를 받는다. 닫기는 잠금마다라
    `closed_at` 은 받지 않는다(`lease_mark`)."""
    if field not in ("stop_sent_at", "alerted_at"):
        raise ValueError(f"옛 세대 단위로 찍는 칸이 아니다: {field!r}")
    cur = conn.execute(
        f"UPDATE session_lease SET {field}=? WHERE old_bg=? AND closed_at IS NULL"
        f" AND {field} IS NULL", (at or _now(), old_bg))
    conn.commit()
    return cur.rowcount > 0


def coord_slot(conn):
    """현재 조정자 칸 — 없으면 None."""
    r = conn.execute("SELECT * FROM coord_slot WHERE id=1").fetchone()
    return dict(r) if r else None


def coord_slot_set(conn, sid, bg_id, gen):
    conn.execute(
        "INSERT OR REPLACE INTO coord_slot(id,sid,bg_id,gen,since)"
        " VALUES(1,?,?,?,?)", (sid or "", bg_id, int(gen), _now()))
    conn.commit()


def coord_slot_fill_sid(conn, bg_id, sid):
    """칸이 아직 그 bg 를 가리키고 sid 가 비어 있으면 sid 만 채운다 — 채웠으면 True. 띄운 순간엔
    레지스트리가 비어 sid 를 모른다(`coord._launch_new`). `since`(띄운 시각)는 건드리지 않는다 —
    `coord.call` 의 「방금 띄웠다」 유예가 그 값을 잰다(`coord_slot_set` 으로 채우면 유예가 다시 시작된다)."""
    cur = conn.execute(
        "UPDATE coord_slot SET sid=? WHERE id=1 AND bg_id=? AND sid=''", (sid, bg_id))
    conn.commit()
    return cur.rowcount > 0


def coord_event_add(conn, coord_issue, frag_issue, kind, text):
    if kind not in COORD_EVENT_KINDS:
        raise ValueError(f"조정 사건 종류가 아니다: {kind!r}")
    cur = conn.execute(
        "INSERT INTO coord_event(coord_issue,frag_issue,kind,text,created)"
        " VALUES(?,?,?,?,?)",
        (int(coord_issue), int(frag_issue), kind, text or "", _now()))
    conn.commit()
    return cur.lastrowid


def _claim_cutoff():
    return (_dt.datetime.fromisoformat(_now()[:19])
            - _dt.timedelta(minutes=COORD_CLAIM_STALE_MIN)
            ).isoformat(timespec="seconds")


def coord_events_pending(conn):
    """아직 안 보낸 사건 — 선점이 없거나 묵은 것. 오래된 것부터."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM coord_event WHERE delivered_at IS NULL"
        " AND (claimed_at IS NULL OR claimed_at < ?) ORDER BY id",
        (_claim_cutoff(),))]


def coord_event_claim(conn, eid):
    """한 사건을 선점한다 — 잡았으면 True. 한 문장짜리 조건부 UPDATE 라 두 배달이 같은
    행을 동시에 잡지 못한다(`claim_issue_tag` 와 같은 관용)."""
    cur = conn.execute(
        "UPDATE coord_event SET claimed_at=? WHERE id=? AND delivered_at IS NULL"
        " AND (claimed_at IS NULL OR claimed_at < ?)",
        (_now(), int(eid), _claim_cutoff()))
    conn.commit()
    return cur.rowcount > 0


def coord_event_done(conn, eids):
    now = _now()
    conn.executemany(
        "UPDATE coord_event SET delivered_at=?, claimed_at=COALESCE(claimed_at, ?)"
        " WHERE id=?", [(now, now, int(e)) for e in eids])
    conn.commit()


def coord_event_release(conn, eids, count=True):
    """선점을 푼다 — count 면 tries 를 올린다(보내기 실패). 바뀐 뒤 행들."""
    ids = [int(e) for e in eids]
    if not ids:
        return []
    bump = ", tries=tries+1" if count else ""
    conn.executemany(
        f"UPDATE coord_event SET claimed_at=NULL{bump} WHERE id=?"
        " AND delivered_at IS NULL", [(i,) for i in ids])
    conn.commit()
    q = ",".join("?" * len(ids))
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM coord_event WHERE id IN ({q}) ORDER BY id", ids)]


def coord_last_delivered(conn, coord_issue):
    r = conn.execute("SELECT MAX(delivered_at) FROM coord_event WHERE coord_issue=?",
                     (int(coord_issue),)).fetchone()
    return r[0] if r else None


def coord_event_since(conn, frag_issue, kind, since):
    """그 조각의 `kind` 사건 가운데 `since` 와 같은 초이거나 그 뒤에 쓴 가장 최근 것의 id — 없으면 None.
    멈춘 조각 감시(`coord.check_stalled`, 이슈 #883)가 같은 일화에 두 번 알리지 않는 문턱이다. `created` 와
    `since`(머지 요청 `updated`) 둘 다 `_now()` 꼴이라 문자열로 견준다."""
    r = conn.execute(
        "SELECT id FROM coord_event WHERE frag_issue=? AND kind=? AND created>=?"
        " ORDER BY id DESC LIMIT 1", (int(frag_issue), kind, since)).fetchone()
    return r[0] if r else None


def coord_issues_open(conn):
    """열린 조정 이슈 — 번호순. 목록형이라 `issue_task` 뷰를 읽는다(조각 누수 그물)."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done'"
        " AND instr(',' || tags || ',', ',' || ? || ',') > 0 ORDER BY id",
        (COORD_TAG,))]


def coord_fragments(conn):
    """열린 조정 이슈의 조각 — 번호순. 조각의 상태·보관은 거르지 않는다(부르는 쪽 몫). 조각 판정은 직접 부모의
    조정 태그뿐이다(`coord.parent_coord` 의 SQL 짝 — 조각의 자식은 조각이 아니다). 목록형이라 `issue_task` 뷰를
    읽고, 바깥 표는 별칭 없이 `issue_task.parent_id` 로 짚는다(`without_coord_clause` 와 같은 까닭). 멈춘 조각
    감시(`coord.check_stalled`, 이슈 #883)가 후보를 고르는 첫 거름이다."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE EXISTS (SELECT 1 FROM issue_task cp"
        " WHERE cp.id=issue_task.parent_id AND cp.state<>'done'"
        f" AND {_coord_tagged_sql('cp.tags')}) ORDER BY id", (COORD_TAG,))]


def log_last_at(conn, iid, prefix):
    """그 이슈에서 prefix 로 시작하는 마지막 로그의 시각 — 없으면 None."""
    r = conn.execute(
        "SELECT at FROM issue_log WHERE issue_id=? AND substr(text,1,?)=?"
        " ORDER BY id DESC LIMIT 1", (int(iid), len(prefix), prefix)).fetchone()
    return r["at"] if r else None


def launch_row_of(conn, bg_id):
    """그 세션의 최신 발사(`origin='launch'`) 행 — 없으면 `{}`. 조정자 세대 교체와 새 조정자가
    model·effort 를 물려받는 자리(이슈 #841 spec 9.4). 붙인 행은 발사 옵션이 없어 안 본다
    (`last_launch_session` 과 같은 이유 — 그 함수는 이슈 축, 이 함수는 세션 축이다)."""
    r = conn.execute("SELECT * FROM issue_session WHERE bg_id=? AND origin='launch'"
                     " ORDER BY created DESC, id DESC LIMIT 1", (bg_id,)).fetchone()
    return dict(r) if r else {}


# ── 조정 이슈 트리 판정(이슈 #841 최종 리뷰 I-1) ───────────────────────────
# 조정 이슈는 태그 `조정` 을 단 이슈이고, 조각은 부모가 조정 이슈인 이슈다. 둘은 사람이 목록에서 「클로드/내가/안
# 함」을 누르는 판정 대상이 아니고, 09:00 AI 분류와 브리핑 「새로 생긴 미판정」의 후보도 아니며, 승인 대기열
# (`launch_queue`)이 띄우는 것도 아니다 — 조각은 `coord-launch` 가 원장·의존·산 세션을 보고 띄우고(`coord.
# launch_gate`) 조정 이슈는 조정자가 맡는다. 이 다섯 자리가 같은 판정을 따르도록 아래 셋을 한 벌로 둔다.
# 판정은 **쉼표로 쪼갠 원소 일치**다 — `조정X`·`x조정` 는 조정 이슈가 아니다. `coord.is_coord` 가
# `has_coord_tag` 를 부르고, SQL 의 `instr(',' || tags || ',', ',조정,')` 가 그 짝이다. `LIKE '%조정%'`
# 로 쓰면 둘이 갈라져 화면이 조각이라 부르는 이슈를 발사 길이 일반 이슈로 본다.

def has_coord_tag(tags):
    """쉼표 문자열 `tags` 에 조정 이슈 표식이 원소 하나로 있나 — 값이 없으면(None·빈 문자열) False."""
    return COORD_TAG in (tags or "").split(",")


def _coord_tagged_sql(col):
    """SQL 조건 조각 — 열 `col` 의 쉼표 문자열에 조정 이슈 표식이 원소로 든다(파라미터 하나: `COORD_TAG`).
    `has_coord_tag` 의 SQL 짝이고, `coord_fragments`(위)와 아래 `without_coord_clause` 가
    이 한 식을 쓴다."""
    return f"instr(',' || {col} || ',', ',' || ? || ',') > 0"


def without_coord_clause(coords=False):
    """(SQL 조각, 파라미터 튜플) — 조정 이슈 트리의 행을 거르는 **공통 절**.

    `WHERE` 가 이미 선 SQL 뒤에 그대로 이어 붙이고(`AND …`) 파라미터를 같은 자리에 끼운다(`archive_visible` 과
    같은 관용). 기본은 **조각**(부모가 조정 이슈인 행)만 거른다 — 발사 큐가 쓴다. `coords=True` 면 조정 이슈
    자신도 거른다 — AI 분류 후보와 브리핑 미판정이 쓴다.

    바깥 질의는 `FROM issue_task` 를 별칭 없이 써야 한다: 바깥 열을 `issue_task.parent_id` 처럼 표 이름으로 짚는다 —
    하위 질의에도 `parent_id`·`tags` 가 있어 이름이 없으면 안쪽 표로 읽힌다. 조각을 거르는 일은 SQL 이 한다
    (파이썬 루프에서 `limit` 을 센 뒤가 아니다) — 거른 행이 `limit` 을 먹지 않는다. `issue_task` 뷰만 읽는다."""
    sql = (" AND NOT EXISTS (SELECT 1 FROM issue_task cp WHERE cp.id=issue_task.parent_id"
           f" AND {_coord_tagged_sql('cp.tags')})")
    args = (COORD_TAG,)
    if coords:
        sql += f" AND NOT ({_coord_tagged_sql('issue_task.tags')})"
        args += (COORD_TAG,)
    return sql, args
