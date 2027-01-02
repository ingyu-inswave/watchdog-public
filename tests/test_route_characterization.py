"""라우트 골든 — 콘솔 라우팅을 옮겨도 **밖에서 보이는 행동**이 그대로인지(이슈 #737).

do_GET·_do_post 의 if/elif 사슬을 라우트 표(`routes.py`)로 옮기는 리팩터의 그물이다.
옮기기 **전** 코드로 한 번 뜬 골든(`fixtures/route_golden.json`)을 지금 코드에 다시
찔러 대조한다. 재는 칸은 넷 — 상태 코드, Content-Type 주 형식, 3xx 의 Location,
그리고 어느 갈래가 받았는지 가리키는 표식(아래 `_marker`). 본문 전체를 재지 않는
이유: 화면 글자 하나 고칠 때마다 이 그물이 서면 아무도 안 믿는다. 잡으려는 것은
**다른 갈래로 새는 것**(404 가 handle_update 로 떨어지는 식)과 **응답 형식이 바뀌는
것**이다.

의도한 변경은 `ALLOW` 에 경로별로 적는다 — 이유 한 줄과 함께. 골든 자체를 다시
뜨는 것은 최후 수단이다(뜨는 순간 "원래 무엇이었나"가 사라진다). 다시 떠야 하면:

    ROUTE_GOLDEN_WRITE=tests/fixtures/route_golden.json \\
        python3 -m pytest tests/test_route_characterization.py -q -p no:cacheprovider

**골든은 셋으로 나뉜다**(4단계 판 A, 결정 1083.12). 이 파일의 골든은 핵심(관제소 레인 — 일반 팀
플러그인까지)의 경로만 든다. 프로젝트 플러그인이 받는 경로는 그 플러그인 `tests/` 의
골든이(있으면), 개인 플러그인이 받는 경로(`/ai/usage`, `/ai/s/…`, `/infra/claude`)는 개인 쪽 그 플러그인 `tests/`
의 골든이 잰다 — 모두 옮긴 값 그대로다. 플러그인 쪽 그물은 이 파일의 `cases`·`replay`·`compare`·
`sealed` 를 가져다 쓴다. 핵심 골든에 플러그인 경로가 없음은 `test_route_golden_core_has_no_plugin_route`
가 잰다.

**격리**: conftest 의 autouse 격리에 더해 이 파일은 밖으로 나가는 길 둘을 막는다 —
자식 프로세스(`subprocess.Popen`)와 이 테스트 서버가 아닌 TCP 연결. GET 수십 개를
훑다 보면 ssh·git·mangru·IMAP 을 두드리는 화면이 끼는데, 그 결과는 머신 상태에 따라
갈려 골든을 흔들고, 무엇보다 테스트가 라이브 서비스에 닿으면 안 된다. 막힌 호출은
그 화면의 실패 갈래로 떨어지고, 그것도 골든의 일부다.
"""
import json
import os
import pathlib
import re
import socket
import subprocess

import pytest

import console
import tracker
import ui
from helpers import LiveConsole

GOLDEN = pathlib.Path(__file__).parent / "fixtures" / "route_golden.json"
TOKEN = "route-golden-token"
HUGE = str(10 ** 9)          # 모든 경로 상한(최대 수십 MB)을 넘는다
FORM_CT = "application/x-www-form-urlencoded"
PK = "gold-key"              # 공유 프로젝트 key

# 의도한 행동 변경 — 키는 골든 키 그대로(`"<METHOD> <경로 틀> [<모드>]"`).
# 값은 (이유 한 줄, 바뀐 뒤 기대값의 칸 일부). 여기 오른 키는 골든과 **달라야**
# 하고, 지금 값이 기대값 칸과 맞아야 한다 — "무엇이든 허용" 이 아니라 "이렇게
# 바뀐다" 를 박는다(기대와 다른 쪽으로 바뀌면 선다. 원상 복귀해도 선다).
_NOT_FOUND = {"status": 404, "ctype": "text/html", "marker": "관제소 | 없는 경로"}
ALLOW = {
    # ── Task 3 · 발견 5: 끝 슬래시 동작 경로가 handle_update 로 새던 결함 ──
    # 옛 동작: 제 갈래(`endswith`)를 비껴가 폼 catch-all 의 handle_update 가
    # 제목·본문·태그·상태·우선순위를 폼에 없는 빈 값으로 덮어쓰고 200. 이제 동작
    # 표에 없는 동작이라 404, 필드 무변경(tests/test_issue_action_map.py).
    "POST /issues/{id}/decided/ [token]": ("발견 5 — 덮어쓰기 대신 404", _NOT_FOUND),
    "POST /issues/{id}/wait-decision/ [token]": ("발견 5 — 덮어쓰기 대신 404",
                                                 _NOT_FOUND),
    # ── 이슈 #807: 이어 깨우기 라우트 제거 — 대기 우편함이 없어져 깨울 글이 없다 ──
    # 이슈 #2112 판 2: `/issues/<id>/sessionchat/<한두 마디>` 는 조작 라우트(resp json)가 받는다 — 여전히 404 지만 JSON 이다
    "POST /issues/{id}/sessionchat/wake [token]": ("#807 — 이어 깨우기 제거, 경로째 404(#2112 판 2 — 조작 라우트의 JSON 404)",
                                                   {"status": 404, "ctype": "application/json",
                                                    "marker": "keys:error | 없는 조작이다"}),
    "POST /issues/{id}/sessionchat/wake/ [token]": ("#807 — 이어 깨우기 제거, 경로째 404",
                                                    _NOT_FOUND),
    # ── 이슈 #835: 번호로 가는 길 `/go` 신설 — q 가 없으면 검색으로 넘긴다 ──
    "GET /go [anon]": ("#835 — /go 신설", {"status": 302, "location": "/search?q="}),
    # ── 이슈 #835: 팔레트 데이터에 번호 문법(`jump`) 키가 든다 ──
    "GET /palette/items [anon]": ("#835 — jump 키 추가",
                                  {"marker": "keys:issues,jump,screens"}),
    # ── 이슈 #20808: 세션 번호가 빈 글은 새 회차가 받는다 — 띄운 적 없는 열린 이슈면 여전히 400 이고 까닭만 다르다 ──
    **{f"POST /issues/{{id}}/sessionchat{s} [token]": ("#20808 — 빈 세션 번호는 꼴 오류가 아니라 보낼 세션이 없는 것",
                                                      {"status": 400, "ctype": "text/html",
                                                       "marker": "관제소 | 보낼 세션이 없다 — 이슈 정보에서 세션을 띄운다"}) for s in ("", "/")},
}

# ── Task 4 · 발견 7: 403·413 을 라우트의 resp 한 칸으로 고른다 ──
# 상태 코드는 하나도 안 바뀐다 — 바뀌는 것은 Content-Type(과 그에 딸린 본문 모양)뿐.
_413 = {"status": 413}
_403 = {"status": 403}


def _as(base, ctype):
    return {**base, "ctype": ctype}


_PLAIN, _JSON = "text/plain", "application/json"
ALLOW.update({
    # (1) CLI 평문 라우트의 413 — 403 은 이미 평문이었는데 413 만 HTML 이었다.
    #     셸(bin/issue-attach·issue-scope·merge-request·issue-new 의 spawn)이
    #     본문을 그대로 찍으므로 태그가 새던 자리다.
    **{f"POST /issues/{{id}}/{a}{t} [huge]": (
        "CLI 라우트 413 을 403 과 같은 평문으로", _as(_413, _PLAIN))
       for a in ("attach", "scope", "spawn", "merge-request") for t in ("", "/")},
    # (2) 리포트 업로드·닫기 — CLI(bin/issue-report·issue-close)만 부르는데 맨
    #     문자열을 text/html 로 내던 라우트. 행의 resp 를 plain 으로 바꾸고
    #     403·413·핸들러 응답(200·404·409) 전부를 평문으로 낸다.
    **{f"POST /issues/{{id}}/report{t}?title=golden [{m}]": (
        "리포트 업로드는 평문 라우트", _as({"status": st}, _PLAIN))
       for t in ("", "/") for m, st in (("anon", 403), ("huge", 413),
                                        ("token", 200))},
    **{f"POST /issues/{{id}}/close{t} [{m}]": (
        "닫기는 평문 라우트(413 은 이미 평문이었다)", _as({"status": st}, _PLAIN))
       for t in ("", "/") for m, st in (("anon", 403), ("token", 409))},
    "POST /issues/99999/close [anon]": ("닫기는 평문 라우트", _as(_403, _PLAIN)),
    "POST /issues/99999/close [token]": ("닫기는 평문 라우트 — 없는 이슈 404 도",
                                         _as({"status": 404}, _PLAIN)),
    # (3) 옛 EdgeSquare 질의 POST 둘(토큰 불일치·413 평문)은 프로젝트 플러그인 골든으로 옮겼다가(4단계 판 A) 그 화면과 함께
    #     걷었다(이슈 #20190).
    # (4) JSON 계약 경로의 413 — 403 은 이미 JSON 이었다. /api/ 아래는 표에 없는
    #     경로(없는 주소)도 413 을 JSON 으로 낸다(404 는 그대로 HTML — 413 은
    #     라우팅 앞이라 경로 접두만 본다).
    **{f"POST {p} [huge]": ("/api/ 413 을 JSON 으로", _as(_413, _JSON))
       for p in ("/api/issues", "/api/issues/", "/api/issues/abc",
                 "/api/issues/{id}", "/api/issues/{id}/", "/api/issues/{id}/x",
                 "/api/issuesx")},
    "POST /code-inbox/send [huge]": ("트레이 fetch 가 읽는 JSON 으로(403 과 같다)",
                                     _as(_413, _JSON)),
})

# ── 이슈 #2112 판 2: 세션 대화 조작 라우트(`/issues/<id>/sessionchat/<한두 마디>`, resp json)가 그 아래 경로를 다 받는다 ──
# 옛 사슬의 HTML 로 새던 없는 조작도 같은 라우트의 JSON 이다(`test_route_error_shape` — 403·413 이 라우트 resp 하나). 상태 코드는 그대로.
ALLOW.update({
    **{f"POST /issues/{{id}}/sessionchat/{a} [{m}]": ("#2112 판 2 — 조작 라우트의 JSON", _as(st, _JSON))
       for a in ("wake", "x") for m, st in (("anon", _403), ("huge", _413))},
    "POST /issues/{id}/sessionchat/x [token]": ("#2112 판 2 — 없는 조작은 조작 라우트의 JSON 404",
                                                {"status": 404, "ctype": _JSON, "marker": "keys:error | 없는 조작이다"}),
})

# ── 이슈 #1024: 세션 목록 `/sessions` 되살림 — 302 대신 화면 ──
# 이슈 #2417 — 「대화」 보기를 걷어 맨 `/sessions` 는 세션별이고 제목이 「세션」이다(옛 대화 주소는 `/issues` 로 302).
ALLOW["GET /sessions [anon]"] = ("#1024 — /sessions 되살림 · #2417 — 맨 /sessions 는 세션별",
                                 {"status": 200, "ctype": "text/html", "marker": "관제소 · 세션"})
# 이슈 #2348 — 대화 목록 조각 신설: 들이기 전엔 404 였다. 조각은 `<title>` 이 없어 표식을 안 잰다.
ALLOW["GET /sessions/talk [anon]"] = ("#2348 — 대화 목록 조각", {"status": 200, "ctype": "text/html"})

# ── 이슈 #2348 판 2: 최근 처리 화면을 걷고 옛 주소는 만든 순 「처리된 순」으로 302 ──
ALLOW["GET /recent [anon]"] = ("#2348 판 2 — 처리된 순으로 흡수", {"status": 302, "location": "/issues?view=made&order=done"})

# ── 이슈 #2348 판 2: 채팅 방 화면은 비서 아래 `/assist/chat` 으로 — 옛 `/chat` 은 302(방을 가리키면 질의째 방 화면으로) ──
ALLOW["GET /chat [anon]"] = ("#2348 판 2 — 채팅은 비서로", {"status": 302, "location": "/assist"})
# 들이기 전 값(404 — 코어에 없는 경로)은 바탕 코드(Task 2 까지)에서 떠 골든에 손으로 넣었다(판 1 의 `/sessions/talk` 선례).
ALLOW["GET /assist/chat [anon]"] = ("#2348 판 2 — 채팅 방 화면 이사",
                                    {"status": 200, "ctype": "text/html", "marker": "관제소 · 채팅"})

# ── 이슈 #20059 판 4: 보여 주는 화면 신설 — 들이기 전엔 GET·POST 다 404 였다. `POST /show/`(열쇠 주소의 몫)와 413 은 그대로다 ──
# 목록이 고객부터 서면서 화면 이름이 바뀌었다
for _k in ("GET /projects [anon]", "POST /projects/new [token]"):
    ALLOW[_k] = ("#20796 — 「고객과 프로젝트」", {"status": 200, "ctype": "text/html", "marker": "관제소 · 고객과 프로젝트"})
ALLOW["GET /show [anon]"] = ("#20059 — 보여 주는 화면", {"status": 200, "ctype": "text/html", "marker": "관제소 · 보여 주는 화면"})
ALLOW["POST /show [anon]"] = ("#20059 — 끄기는 폼 토큰", {"status": 403, "ctype": "text/html", "marker": "관제소 | 토큰 불일치"})

# ── 이슈 #2348 판 3: 달력은 일정의 보기로 — 옛 `/calendar` 는 302 (`/calendar/`·`/calendar/event/…` 는 그대로) ──
ALLOW["GET /calendar [anon]"] = ("#2348 판 3 — 달력은 일정의 보기로", {"status": 302, "location": "/plan"})

# ── 이슈 #2348 판 3: 로드맵을 걷고 옛 `/roadmap` 은 이슈로 302(질의는 버린다) ──
ALLOW["GET /roadmap [anon]"] = ("#2348 판 3 — 로드맵 폐기", {"status": 302, "location": "/issues"})

# ── 이슈 #1214 → #20145 판 2: 루트는 코어 지금 화면이었다가 이슈 화면으로 합쳤다 — `/` 는 첫 화면(기본 이슈)으로 302 ──
ALLOW["GET / [anon]"] = ("#20145 판 2 — 「지금」을 이슈로 합쳤다, 들머리 302",
                         {"status": 302, "location": "/issues"})

# ── 이슈 #2348 판 4: 오늘 화면의 조각 여섯을 걷었다 — 골든이 든 `/fragment/dash-tiles` 는 없는 주소(404)가 된다 ──
ALLOW["GET /fragment/dash-tiles [anon]"] = (
    "#2348 판 4 — 오늘 조각 걷음", {"status": 404, "ctype": "text/html",
                                    "marker": "관제소 | 없는 주소다 — /fragment/dash-tiles folder_open 이슈로 search 검색"})

# ── 이슈 #2406 W1: 서비스 워커 `/sw.js` 신설 — 들이기 전엔 404 였다(골든 값은 손으로 넣은 들이기 전 응답, `/sessions/talk` 선례) ──
ALLOW["GET /sw.js [anon]"] = ("#2406 — 서비스 워커", {"status": 200, "ctype": "text/javascript"})

# ── 이슈 #1400: 이슈 JSON 에 판에 정한 발사 옵션 두 칸(`launch_model`·`launch_effort`)이 든다 —
# `bin/issue set --model --effort` 의 응답이 고친 값을 그대로 보여야 한다 ──
# 이슈 #1556: 요건 칸 셋(`is_req`·`req_id`·`recipient`)도 든다 — `bin/issue-req list` 가 읽는다.
ALLOW["GET /api/issues/{id} [token]"] = (
    "#1400 — 발사 옵션 두 칸 추가 · #1556 — 요건 칸 셋 추가",
    {"status": 200, "ctype": "application/json",
     "marker": "keys:body,channel,created,done_at,due,id,is_req,kind,launch_effort,launch_model,maint,owner,"
               "pinned,prio,promised,rank,recipient,req_id,requester,sessions,size,state,summary,support_url,"
               "tags,title,today_on,updated"})

# ── 이슈 #1082: 맨 `/issues` 가 작업 흐름 — 옛 목록은 쿼리(`?view=list`·필터)가 있을 때만 ──
# 그때 제목이 「관제소 · 작업 흐름」으로 바뀌어 허용 항목을 뒀는데, #1118 이 두 보기 「차례별 · 상태별」을 한 화면으로
# 묶으며 제목을 「이슈」로 되돌려 골든과 다시 같아졌다(spec 1113 §4.6) — 그래서 `GET /issues [anon]` 허용 항목이 없다.

# ── 이슈 #1082: 작업 흐름 조각 셋 신설 — 들이기 전엔 셋 다 404 였다. 조각은 `<title>` 이 없어 표식을 안 잰다
# (목록 조각은 고리 SVG 의 `<title>` 이 첫 일치라 데이터에 따라 흔들린다) ──
for _p in ("/issues/flow", "/issues/{id}/panel", "/merge/strip"):
    ALLOW[f"GET {_p} [anon]"] = ("#1082 — 작업 흐름 조각(목록, 상세 패널, 머지 띠)",
                                 {"status": 200, "ctype": "text/html"})

# ── 이슈 #20018 판 3: 진단 조각 신설 — 들이기 전엔 404 였다 ──
ALLOW["GET /issues/{id}/diag [anon]"] = ("#20018 — 옛 「지금」 화면 시트의 진단 조각", {"status": 200, "ctype": "text/html"})

# ── 이슈 #20018 판 4: 예약 창 신설 — 들이기 전엔 GET·POST 다 404 였다. 빈 폼은 모르는 동작이라 400 까닭 화면이다 ──
ALLOW["GET /issues/{id}/resv [anon]"] = ("#20018 — 예약 창", {"status": 200, "ctype": "text/html", "marker": "관제소 · 예약 띄우기"})
for _p in ("resv", "resv/"):
    ALLOW[f"POST /issues/{{id}}/{_p} [token]"] = ("#20018 — 예약 걸기·변경·취소",
                                                   {"status": 400, "ctype": "text/html", "marker": "관제소 · 예약"})

# ── 이슈 #1180: 「이 이슈로 돌아가기」가 카드 속 전폭 단추에서 글 링크(`<p class="meta">`)로 — 오류 화면에
# 첫 `<div class="card">` 가 없어져 표식이 제목만 남는다. 상태·형식은 그대로다 ──
for _k, _t, _st in (("archive", "이슈", 400), ("archive/", "이슈", 400), ("attach-form", "이슈", 404),
                    ("dep", "선행 지정", 400), ("dep/", "선행 지정", 400), ("owner", "이슈", 400)):
    ALLOW[f"POST /issues/{{id}}/{_k} [token]"] = (
        "#1180 — 돌아가기는 글 링크", {"status": _st, "ctype": "text/html", "marker": f"관제소 · {_t}"})

# ── 이슈 #20808: 이슈에 묶인 세션이 없으면 세션 번호의 꼴을 보기 전에 「보낼 세션이 없다」로 답한다 — 상태와 형식은 그대로다 ──
for _k in ("sessionchat", "sessionchat/"):
    ALLOW[f"POST /issues/{{id}}/{_k} [token]"] = (
        "#20808 — 보낼 세션이 없다는 까닭이 먼저", {"status": 400, "ctype": "text/html",
                                                    "marker": "관제소 | 보낼 세션이 없다 — 이슈 정보에서 세션을 띄운다"})

# ── 이슈 #20619: 옛 「상태별」 목록의 쓰기 주소 셋 — 화면을 걷어 아무것도 바꾸지 않고 410 을 낸다(`oldissues.py`) ──
for _k in ("/issues/merge-launch", "/issues/owner-propose-launch", "/issues/{id}/verdict", "/issues/{id}/verdict/"):
    ALLOW[f"POST {_k} [token]"] = ("#20619 — 걷은 화면의 쓰기 주소는 410", {"status": 410, "ctype": "text/html"})

# ── 이슈 #20871: 통화 주소 신설 — 들이기 전엔 다 404 HTML 이었다. 토큰 없이는 403, 상한은 413, 둘 다 JSON 이다(`calldoor`) ──
ALLOW.update({
    f"{m} {p} [{mode}]": ("#20871 — 통화 주소", _as(st, _JSON))
    for m, p, mode, st in (("GET", "/call/now", "anon", _403), ("GET", "/call/down/x", "anon", _403), ("GET", "/call/words", "anon", _403),
                           *(("POST", p, mode, st) for p in ("/call/start", "/call/act/x", "/call/up/x/1")
                             for mode, st in (("anon", _403), ("huge", _413))))
})


# ── 경로 목록 ───────────────────────────────────────────────────────────────
# `{id}` 는 공유 이슈, `{pk}` 는 공유 프로젝트 key, `{css}` 는 셸 CSS 자산 이름이다.
# token 모드에서 `{id}`·`{pk}` 는 **케이스마다 새로 만든** 이슈·프로젝트로 바뀐다 —
# 토큰이 통과한 갈래는 실제로 쓴다(닫기·삭제·갱신). 한 이슈를 돌려 쓰면 앞 케이스가
# 바꾼 상태가 뒤 케이스로 번져, 한 갈래의 의도한 변경이 무관한 수십 행을 흔든다.

GET_PATHS = [
    "/call/now", "/call/down/x", "/call/words",      # 통화(이슈 #20871)
    "/", "/fragment/dash-tiles", "/fragment/no-such", "/infra", "/infra/",
    "/roadmap", "/calendar", "/calendar/", "/calendar/event/e1",
    "/calendar/event/", "/calendar/event/a/b", "/plan", "/projects",
    "/projects/", "/projects/index.txt", "/projects/{pk}", "/projects/{pk}/",
    "/projects/{pk}/brief", "/projects/{pk}/file/1", "/projects/{pk}/nope",
    "/projects/no-such-key", "/projects/x", "/customers/", "/customers/99999", "/customers/99999/body", "/customers/99999/mail", "/batch", "/merge", "/merge/",
    "/merge/1/log", "/merge/x/log", "/search", "/go", "/search/hits", "/issues",
    "/issues/", "/issues/{id}", "/issues/{id}/", "/issues/{id}/file/1",
    "/issues/{id}/file/1/img", "/issues/{id}/report/1",
    "/issues/{id}/report/1/delete", "/issues/{id}/state", "/issues/{id}/log",
    "/issues/{id}/session", "/issues/{id}/close", "/issues/{id}/split",
    "/issues/{id}/summary", "/issues/{id}/sessionchat",
    "/issues/{id}/sessionchat/wake", "/issues/{id}/decided",
    "/issues/{id}/wait-decision", "/issues/{id}/spawn",
    "/issues/{id}/no-such-action", "/issues/{id}/a/b/c", "/issues/99999",
    "/issues/abc", "/issues/merge", "/issuesx", "/nightly/", "/nightly/2026-01-01",
    "/docs-stale/", "/docs-stale/2026-01-01", "/briefing", "/briefing/",
    "/briefing/2026-01-01/open", "/briefing/x", "/live", "/live/x",
    "/palette/items", "/code-inbox/targets", "/code-inbox/status", "/code",
    "/code/x", "/git/x", "/inbox", "/inbox/", "/inbox/1", "/decisions",
    "/recent", "/chat", "/assist", "/assist/chat", "/api/issues", "/api/issues/",
    "/api/issues/{id}", "/api/issues/{id}/decision-graph", "/api/issues/abc",
    "/api/decisions", "/api/session/abcdef12/issues", "/settings", "/keys",
    "/notifications", "/notifications/read", "/assist/mail/x", "/favicon.ico",
    "/assets/msr.woff2", "/assets/{css}", "/assets/no-such.css", "/meetings",
    "/meetings/m1", "/meetings/m1/clip/1", "/meetings/m1/picks", "/meetings/join", "/docs", "/docs/", "/docs/x",
    "/memos", "/memos/m1", "/ai", "/claude-run", "/verdict", "/relay", "/sessions",
    "/work", "/o/x", "/pending", "/confirm", "/confirm?name=no-such",
    "/no-such-route", "/op",
    "/device",                              # 이슈 #20757 — 문이 설 수 없는 이 콘솔에는 없는 주소다
    # 이슈 #1082 — 작업 흐름의 조각 셋(목록, 상세 패널, 머지 띠). 골든 값은 들이기 전 코드의 응답이다
    "/issues/flow", "/issues/{id}/panel", "/merge/strip",
    # 이슈 #2348 — 대화 목록 조각. 골든 값은 들이기 전 코드의 응답(404)이다
    "/sessions/talk",
    # 이슈 #20018 판 3 — 옛 「지금」 화면 시트의 진단 조각. 골든 값은 들이기 전 코드의 응답(404)이다
    "/issues/{id}/diag",
    # 이슈 #20018 판 4 — 예약 창. 골든 값은 들이기 전 코드의 응답(404)이다
    "/issues/{id}/resv",
    # 이슈 #2406 W1 — 서비스 워커. 골든 값은 들이기 전 코드의 응답(404)이다
    "/sw.js",
    # 이슈 #20059 판 4 — 보여 주는 화면(정확 경로). 골든 값은 들이기 전 코드의 응답(404)이다
    "/show",
    # 이슈 #20789 — 지난번 이야기 한 장과 조각 넷, 기록과 고객 이름. 골든 값은 들인 때의 응답이다(한 장은 없는 일정이라 404 안내)
    "/assist/meet/ev1", "/fragment/premeet", "/fragment/premeet-mail",
    "/assist/meet", "/fragment/premeet-log", "/fragment/premeet-pick",
    # 이슈 #20795 — 막힌 이슈의 쪽과 목록 조각. 골든 값은 들인 때의 응답이다. `/issues/stuck.json` 은 세션 목록을 모았느냐로 200·503 이 갈려 여기 두지 않는다
    # (`tests/test_stuck_page.py` 가 잰다)
    "/issues/stuck", "/issues/stuck/list",
]

# GET 인데 헤더 토큰으로 갈리는 경로 — 토큰 있음/없음 둘 다 잰다.
GET_TOKEN_PATHS = [p for p in GET_PATHS if p.startswith("/api/")]

# 본문을 읽기 전에 갈리는 CLI·업로드 경로와 그 이웃(슬래시 꼬리·접두 옆집).
POST_RAW = [
    "/issues/{id}/report?title=golden", "/issues/{id}/close",
    "/issues/{id}/attach", "/issues/{id}/spawn", "/issues/{id}/handoff",
    "/issues/{id}/scope", "/issues/{id}/milestone", "/api/issues/{id}",
    "/issues/{id}/merge-request", "/issues/{id}/owner-hint",
    "/issues/{id}/commits", "/projects/{pk}/brief", "/issues/merge",
    "/issues/{id}/file", "/issues/{id}/sessionchat", "/projects/{pk}/file",
    "/issues/{id}/pan?k=1",                 # 이슈 #1779 — 판 상태 바꾸기(bin/issue-pan)
    "/api/door/code", "/api/door/list", "/api/door/status", "/api/door/on",         # 이슈 #20757 — 문이 설 수 없는 콘솔에는 없는 주소다
    "/api/door/close", "/api/door/off", "/api/door/pass",
]
POST_NEIGHBOURS = [
    "/issues/{id}/closex", "/issues/{id}/close/x", "/issues/{id}//close",
    "/issues/abc/close", "/issues/99999/close", "/issues/merge//",
    "/issues/mergex", "/issues//merge", "/api/issues", "/api/issues/",
    "/api/issues/abc", "/api/issues/{id}/x", "/api/issuesx",
    "/projects/{pk}/briefx", "/projects/x/brief", "/projects/{pk}/file/1",
    "/issues/{id}/report/1", "/issues/{id}/report/x", "/issues/{id}/file/x",
    "/issues/{id}/sessionchat/x", "/issues/{id}/attach-form",
    "/issues/{id}/milestone-launch", "/issues/{id}/owner",
]
POST_FORM = [
    "/call/start", "/call/act/x", "/call/up/x/1",
    "/op", "/claude-run", "/code-inbox/send",
    "/issues/{id}/sessionchat/wake", "/pending", "/memo", "/inbox/new",
    "/inbox/1/add", "/inbox/1/group", "/inbox/1/launch",
    "/assist/event/delete", "/assist/event", "/settings/save",
    "/keys/save", "/notifications/read", "/notifications/pref",
    "/assist/mail-to-issue", "/chat/pick", "/chat/subscribe",
    "/chat/unsubscribe", "/issues/{id}/file/1/delete",
    "/issues/{id}/report/1/delete", "/issues/{id}/log/1/delete",
    "/issues/{id}/log", "/issues/{id}/decided", "/issues/{id}/wait-decision",
    "/issues/{id}/session", "/sessions/stop", "/sessions/cleanup",
    "/issues/{id}/session/kill", "/batch/new", "/batch/1/run",
    "/batch/1/toggle", "/batch/1/schedules", "/batch/1/delete",
    "/decisions/1/answer", "/decisions/1/reopen", "/merge/auto",
    "/merge/push", "/merge/resume", "/merge/1/run", "/merge/1/cancel",
    "/merge/1/approve", "/merge/1/retry", "/merge/1/dismiss",
    "/projects/{pk}/file/1/delete", "/projects/new", "/projects/{pk}/edit",
    "/projects/{pk}/context", "/projects/{pk}/revert",
    "/projects/{pk}/milestone", "/projects/{pk}/milestone/delete",
    "/projects/{pk}/milestone/date", "/projects/{pk}/person",
    "/projects/{pk}/person/delete", "/projects/{pk}/delete", "/issues/new",
    "/issues/reorder", "/issues/merge-launch", "/issues/scan-act",
    "/issues/owner-propose-launch", "/issues/{id}", "/issues/{id}/state",
    "/issues/{id}/next", "/issues/{id}/date", "/issues/{id}/sched",
    "/issues/{id}/parent", "/issues/{id}/reinterpret", "/issues/{id}/pin", "/issues/{id}/req",
    "/issues/{id}/merge-rollback", "/issues/{id}/followup",
    "/issues/{id}/delete", "/issues/{id}/dep", "/issues/{id}/verdict", "/issues/{id}/resv",
    "/issues/{id}/summary", "/issues/{id}/archive", "/issues/{id}/unarchive",
    "/issues/{id}/split", "/issues/{id}/no-such-action", "/issues",
    "/meetings/upload", "/meetings/m1/rerun", "/meetings/m1/delete",
    "/meetings/m1/speakers/name", "/meetings/m1/terms/add",
    "/meetings/m1/to-issues", "/meetings/m1/share", "/meetings/m1/reviewed",
    # 이슈 #20788 — 고를 할 일의 JSON 동작 넷. 골든 값은 들인 때의 응답이다(없는 회의록이라 404 JSON)
    "/meetings/m1/picks", "/meetings/m1/me", "/meetings/m1/tidied", "/meetings/m1/fielded",
    # 이슈 #20811 — 나뉜 녹음 합치기의 단추. 골든 값은 들인 때의 응답이다(토큰 없이 보내 403 이다)
    "/meetings/join", "/meetings/join/apart", "/meetings/join/rec", "/meetings/join/settle",
    "/meetings/m1/unjoin", "/meetings/m1/rejoin", "/meetings/m1/now",
    # 이슈 #20789 — 지난번 이야기의 JSON POST 셋. 골든 값은 들인 때의 응답이다
    "/assist/meet/fix", "/assist/meet/make", "/assist/meet/told",
    "/assist/meet/names", "/assist/meet/names/delete",
    "/memos/upload", "/memos/m1/rerun", "/memos/m1/delete",
    "/memos/m1/to-issues", "/calendar/issue/new", "/calendar/event/new",
    "/calendar/event/move", "/calendar/event/e1/delete",
    "/calendar/event/e1/nope", "/", "/no-such-route",
    "/device",                              # 이슈 #20757 — 위 GET 과 같다
    "/settings/door/off", "/settings/door/on", "/settings/door/close",      # 이슈 #20757 — 문이 설 수 없는 콘솔에는 없는 주소다
    "/show",                                # 이슈 #20059 판 4 — 끄기. `/show/` 는 열쇠 주소의 몫이라 404 그대로다
]


def _with_slash(paths):
    """각 경로와 그 슬래시 꼬리 변형(쿼리는 꼬리 뒤에 그대로)."""
    out = []
    for p in paths:
        out.append(p)
        path, _, query = p.partition("?")
        if not path.endswith("/"):
            out.append(path + "/" + ("?" + query if query else ""))
    return out


def _token_scoped(path):
    """token 모드를 재는 경로 — 쓰기가 **격리된 트래커 DB** 에 머무는 갈래만.

    `/op`·`/settings/save`·`/merge/push` 류는 토큰이 통과하면 conftest 격리 밖(라이브
    `~/.watchdog` 파일·원격 명령)으로 나갈 수 있어 anon·huge 모드로만 잰다 —
    그 경로들의 403·413 은 그것으로 이미 박힌다."""
    return (path.startswith(("/issues", "/api/issues", "/projects/", "/decisions/"))
            or re.match(r"/merge/\d", path) is not None)


def cases(get_paths=None, post_raw=None, post_form=None, post_neighbours=None):
    """[(키, method, 경로 틀, 모드)] — 순서가 계약이다(공유 상태는 이 순서로 바뀐다).
    인자를 주면 그 목록으로 짓는다 — 플러그인 쪽 골든 그물이 제 경로만 넘긴다(4단계 판 A)."""
    get_paths = GET_PATHS if get_paths is None else get_paths
    post_raw = POST_RAW if post_raw is None else post_raw
    post_form = POST_FORM if post_form is None else post_form
    post_neighbours = POST_NEIGHBOURS if post_neighbours is None else post_neighbours
    out = []
    for p in get_paths:
        out.append(("GET", p, "anon"))
    for p in get_paths:
        if p.startswith("/api/"):
            out.append(("GET", p, "token"))
    post = _with_slash(post_raw + post_form) + post_neighbours
    seen = set()
    for p in post:
        if p in seen:
            continue
        seen.add(p)
        out.append(("POST", p, "anon"))
        out.append(("POST", p, "huge"))
        if _token_scoped(p):
            out.append(("POST", p, "token"))
    return [(f"{m} {p} [{mode}]", m, p, mode) for m, p, mode in out]


# ── 요청·기록 ───────────────────────────────────────────────────────────────

def _multipart(fields):
    b = "routegoldenboundary"
    parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
             for k, v in fields]
    parts.append(f"--{b}--\r\n")
    return "".join(parts).encode(), f"multipart/form-data; boundary={b}"


def _is_multipart_route(path):
    path = path.split("?")[0].rstrip("/")
    return (re.fullmatch(r"/issues/[^/]+/(file|sessionchat)", path) is not None
            or re.fullmatch(r"/projects/[^/]+/file", path) is not None)


def _request_parts(method, path, mode):
    """(headers, body) — 모드별 요청 모양."""
    if method == "GET":
        return ({"X-Watchdog-Token": TOKEN} if mode == "token" else {}), b""
    if mode == "huge":
        return {"Content-Type": FORM_CT, "X-Watchdog-Token": TOKEN,
                "Content-Length": HUGE}, b""
    fields = [("token", TOKEN)] if mode == "token" else [("x", "1")]
    if _is_multipart_route(path):
        body, ct = _multipart(fields)
    else:
        body, ct = "&".join(f"{k}={v}" for k, v in fields).encode(), FORM_CT
    headers = {"Content-Type": ct}
    if mode == "token":
        headers["X-Watchdog-Token"] = TOKEN
    return headers, body


_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
_CARD_RE = re.compile(r'<div class="card">(.*?)</div>', re.S)


def _squash(text, limit=80):
    """표식 한 줄 — 태그를 걷고 공백을 모으고 **숫자를 N 으로** 접는다(개수·시각·
    이슈 번호가 흔드는 자리를 한꺼번에 닫는다. 갈래는 문구로 가리킨다)."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\d+", "N", text)[:limit]


def _norm_ids(text, ids, keys):
    for iid in sorted(ids, key=lambda x: -len(str(x))):
        text = re.sub(r"(?<=/issues/)%d(?!\d)" % iid, "<id>", text)
        text = re.sub(r"(?<=#)%d(?!\d)" % iid, "<id>", text)
    for k in sorted(keys, key=len, reverse=True):
        text = text.replace(f"/projects/{k}", "/projects/<pk>")
    return text


def _marker(status, ctype, body):
    """어느 갈래가 받았는지 — 형식별로 **흔들리지 않는** 한 조각만.

    HTML 은 `<title>` 에, 오류(≥400)면 첫 카드 문구를 더한다(`_page` 오류 화면은 제목이
    다 같아 문구가 갈래를 가린다). 평문은 첫 줄, JSON 은 키 목록(+ error 문구).
    그 밖(이미지·폰트·CSS·스트림)은 표식 없음 — 상태와 형식으로 충분하다."""
    if ctype == "text/html":
        m = _TITLE_RE.search(body)
        c = _CARD_RE.search(body) if status >= 400 else None
        if m is None and c is None:
            # 껍데기 없는 맨 문자열(리포트·close 가 평문을 HTML 로 내던 갈래) —
            # 오류 쪽만 첫 줄을 잰다. 200 조각은 데이터가 곧 본문이라 흔들린다.
            return _squash(body.split("\n", 1)[0]) if status >= 300 else ""
        mark = _squash(m.group(1)) if m else ""
        if c:
            # 카드가 없는 오류 화면(자기 껍데기를 그리는 화면)은 제목으로 족하다 —
            # 본문을 통째로 접으면 내비 글자까지 표식이 되어 무관한 변경에 선다.
            mark += " | " + _squash(c.group(1))
        return mark
    if ctype == "text/plain":
        return _squash((body.splitlines() or [""])[0])
    if ctype == "application/json":
        try:
            obj = json.loads(body)
        except ValueError:
            return "json?"
        if isinstance(obj, dict):
            mark = "keys:" + ",".join(sorted(obj))
            if isinstance(obj.get("error"), str):
                mark += " | " + _squash(obj["error"])
            return mark
        return type(obj).__name__
    return ""


def _record(status, headers, body, ids, keys):
    ctype = (headers.get("content-type") or "").split(";")[0].strip()
    rec = {"status": status, "ctype": ctype}
    if 300 <= status < 400:
        loc = _norm_ids(headers.get("location", ""), ids, keys)
        rec["location"] = re.sub(r"\d{4}-\d{2}-\d{2}", "<date>", loc)
    mark = _marker(status, ctype, body)
    if mark:
        rec["marker"] = re.sub(r"N{1,}-N{1,}-N{1,}", "<date>", mark)
    return rec


# ── 격리 ────────────────────────────────────────────────────────────────────

@pytest.fixture
def sealed(monkeypatch, https_console_base, code_server_base):
    """콘솔을 띄우고 밖으로 나가는 길을 막는다 — (lc, seed) 를 준다.

    골든은 https 관제소와 code-server 주소가 있는 사이트에서 떴다 — 사이트 설정이 없는 스위트
    (이슈 #1050)에서도 같은 조건으로 재려고 두 주소를 문서용 대역 값으로 세운다."""
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)

    def _no_proc(*a, **kw):
        raise OSError("route golden: 자식 프로세스 금지")
    monkeypatch.setattr(subprocess, "Popen", _no_proc)

    lc = LiveConsole()
    port = lc.srv.server_address[1]
    real_connect = socket.create_connection

    def _only_self(address, *a, **kw):
        host, p = address[0], address[1]
        if host in ("127.0.0.1", "localhost") and p == port:
            return real_connect(address, *a, **kw)
        raise OSError(f"route golden: 외부 연결 금지 {host}:{p}")
    monkeypatch.setattr(socket, "create_connection", _only_self)

    conn = tracker.connect()
    try:
        seed_id = _new_issue(conn)
        assert tracker.project_create(conn, PK, "골든 프로젝트")
    finally:
        conn.close()
    with lc:
        yield lc, seed_id


def _new_issue(conn):
    iid = tracker.create(conn, "골든 이슈", body="골든 본문 — 지워지면 안 된다",
                         state="doing", prio="high", tags="alpha", size="M")
    assert iid
    return iid


_fresh_n = [0]


def _fresh_project(conn):
    _fresh_n[0] += 1
    key = f"gold-t{_fresh_n[0]}"
    assert tracker.project_create(conn, key, "골든 새 프로젝트")
    return key


def replay(lc, seed_id, case_list=None):
    """전 케이스(`case_list`, 기본은 이 파일의 `cases()`)를 찔러 {키: 기록} 을 낸다."""
    css = sorted(n for n in ui._ASSETS if n.endswith(".css"))
    ids, keys = [seed_id], [PK]
    out = {}
    for key, method, tmpl, mode in (cases() if case_list is None else case_list):
        iid, pk = seed_id, PK
        if mode == "token" and ("{id}" in tmpl or "{pk}" in tmpl):
            conn = tracker.connect()
            try:
                if "{id}" in tmpl:
                    iid = _new_issue(conn)
                    ids.append(iid)
                if "{pk}" in tmpl:
                    pk = _fresh_project(conn)
                    keys.append(pk)
            finally:
                conn.close()
        path = (tmpl.replace("{id}", str(iid)).replace("{pk}", pk)
                .replace("{css}", css[0] if css else "none.css"))
        headers, body = _request_parts(method, path, mode)
        status, rh, text = lc.request(method, path, headers, body)
        out[key] = _record(status, rh, text, ids, keys)
    return out


# ── 테스트 ──────────────────────────────────────────────────────────────────

def compare(got, golden, allow):
    """골든과 다른 칸의 설명 줄 목록 — 비면 맞다. 허용 목록(`allow`)의 키는 골든과 **달라야** 하고
    기대값 칸과 맞아야 한다(위 `ALLOW` 머리말)."""
    bad = [f"{k}\n    골든 {golden[k]}\n    지금 {got[k]}"
           for k in sorted(golden) if k not in allow and golden[k] != got[k]]
    for k, (_why, want) in sorted(allow.items()):
        if golden[k] == got[k]:
            bad.append(f"{k}\n    허용 목록에 있는데 골든과 같다(의도한 변경이 안 났다)")
        elif any(got[k].get(f) != v for f, v in want.items()):
            bad.append(f"{k}\n    기대 {want}\n    지금 {got[k]}")
    return bad


def test_routes_match_golden(sealed):
    lc, seed_id = sealed
    got = replay(lc, seed_id)
    target = os.environ.get("ROUTE_GOLDEN_WRITE")
    if target:
        doc = {"_about": GOLDEN_ABOUT, "cases": got}
        pathlib.Path(target).write_text(
            json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        pytest.skip(f"골든을 새로 떴다: {target} ({len(got)}건)")
    golden = json.loads(GOLDEN.read_text())["cases"]
    assert sorted(got) == sorted(golden), (
        "케이스 목록이 골든과 다르다 — 경로 목록을 고쳤으면 골든을 다시 떠라"
        f" (골든에만 {sorted(set(golden) - set(got))[:10]},"
        f" 지금만 {sorted(set(got) - set(golden))[:10]})")
    bad = compare(got, golden, ALLOW)
    assert not bad, f"골든과 다른 {len(bad)}건:\n" + "\n".join(bad[:40])


def test_allow_list_names_real_cases():
    """허용 목록의 키가 골든에 실제로 있어야 한다 — 오타 난 키는 아무것도 안
    허용하면서 "허용했다" 고 읽힌다."""
    golden = json.loads(GOLDEN.read_text())["cases"]
    assert set(ALLOW) <= set(golden), sorted(set(ALLOW) - set(golden))


def test_every_case_path_resolves_unambiguously():
    """골든의 모든 경로에서 표가 모호함 없이 한 행 이하를 고른다 — 술어가 둘 맞으면
    `resolve` 가 던지고, 그것은 요청 중이면 500 으로 숨는다. 여기서 먼저 드러낸다."""
    for _key, method, tmpl, _mode in cases():
        path = tmpl.replace("{id}", "7").replace("{pk}", PK).replace("{css}", "a.css")
        path = path.split("?")[0]
        reg = console.GET_ROUTES if method == "GET" else console.POST_ROUTES
        reg.resolve(method, path)       # AmbiguousRoute 면 여기서 선다


def _plugin_route_literals(plugin_py):
    """플러그인 `plugin.py` 가 `reg.get/post/prefix` 에 글자 그대로 넘긴 경로 — (종류, 경로). 접두를
    상수로 넘기는 플러그인(mangru 의 `SESSION_PREFIX`)은 그 플러그인 골든이 키를 든다."""
    import ast
    out = []
    for n in ast.walk(ast.parse(plugin_py.read_text(encoding="utf-8"))):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in ("get", "post", "prefix") and n.args
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)
                and n.args[0].value.startswith("/")):
            out.append((n.func.attr, n.args[0].value))
    return out


def _out_of_lane_plugin_dirs():
    """관제소 레인 밖 플러그인 — 프로젝트 플러그인과 개인 플러그인(있으면)."""
    from pubgate import PROJECT_PLUGINS
    wd = GOLDEN.parent.parent.parent
    dirs = [wd / "plugins" / n for n in PROJECT_PLUGINS]
    dirs += sorted(p.parent for p in (wd.parent / "watchdog-personal").glob("*/plugin.py"))
    return [d for d in dirs if (d / "plugin.py").is_file()]


def test_route_golden_core_has_no_plugin_route():
    """핵심 골든은 관제소 레인(바깥 경로 없음, 프로젝트 플러그인 끔)의 콘솔에서 같아야 한다 — 그래서 레인 밖
    플러그인이 받는 경로의 키를 들지 않는다(4단계 판 A). 셋을 잰다: 그 플러그인들의 골든과 키가 안 겹친다,
    그 플러그인이 글자로 등록한 경로가 핵심 골든 키에 없다, 이 프로세스에 실린 그 플러그인의 라우트가 핵심
    골든 키의 경로를 받지 않는다(실렸을 때만 — 관제소 레인에선 공허하다)."""
    core = json.loads(GOLDEN.read_text())["cases"]
    paths = {}
    for key in core:
        method, tmpl = key.split(" ")[:2]
        paths.setdefault((method, tmpl.split("?")[0]), []).append(key)
    names = set()
    for d in _out_of_lane_plugin_dirs():
        names.add(d.name)
        g = d / "tests" / "fixtures" / "route_golden.json"
        if g.is_file():
            shared = set(json.loads(g.read_text())["cases"]) & set(core)
            assert not shared, (d.name, sorted(shared))
        for kind, path in _plugin_route_literals(d / "plugin.py"):
            method = "POST" if kind == "post" else "GET"
            hit = [k for (m, p), ks in paths.items() if m == method for k in ks
                   if (p == path if kind != "prefix" else p.startswith(path))]
            assert not hit, (d.name, path, hit)
    for (method, tmpl), keys in paths.items():
        reg = console.GET_ROUTES if method == "GET" else console.POST_ROUTES
        path = tmpl.replace("{id}", "7").replace("{pk}", PK).replace("{css}", "a.css")
        route = reg.resolve(method, path)
        owner = (route.name.split(":")[0] if route is not None and ":" in route.name else "")
        assert owner not in names, (keys, route.name)


GOLDEN_ABOUT = [
    "이슈 #737 라우트 골든 — test_route_characterization.py 가 대조한다.",
    "떠낸 코드: claude-home main @ 2f292f8ee(라우트 표 도입 전). 그 체크아웃의",
    "tools/watchdog·tools/diff-report 를 임시 디렉터리로 복사하고, 이 테스트 파일과",
    "tests/helpers.py(LiveConsole.request 추가분)만 얹어",
    "`ROUTE_GOLDEN_WRITE=<이 파일> python3 -m pytest tests/test_route_characterization.py`",
    "로 한 번 떴다. 키 = '<METHOD> <경로 틀> [<모드>]' — anon: 토큰 없음,",
    "token: 헤더+필드 토큰(케이스마다 새 이슈·프로젝트), huge: Content-Length 10^9.",
    "값 = status · ctype(주 형식) · location(3xx) · marker(갈래 표식, 숫자는 N).",
    "의도한 변경은 골든을 고치지 말고 테스트 파일의 ALLOW 에 이유와 함께 적는다.",
]
