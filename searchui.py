"""통합검색 창 하나의 화면 상수(이슈 #1409).

`ICONS` 는 UX 판단 10절 「아이콘 표」를 자리 → 아이콘 이름으로 옮긴 것이다
(`specs/2026-10-30-search-everywhere-consult/ux/decisions.md`). 이 화면 안에서
아이콘 하나는 뜻 하나다.

딕트 값은 `icon_scan` 정규식이 형태로 못 알아보므로 `icon_scan._constant_icons()`
가 이 표를 직접 읽는다 — 여기 넣은 이름은 `bin/regen-msr-subset` 의 입력이 되고,
폰트에 없으면 `tests/test_icons.py` 가 빨개진다(결정 62).
"""

ICONS = {
    "search": "search",                  # 입력 앞, 머리 검색 단추
    "close": "close",                    # 창 닫기(데스크톱)
    "back": "arrow_back",                # 창 닫기(폰)
    "filter": "filter_list",             # 거르기, 화면 목록 「모두 보기」 행
    "preview": "visibility",             # 미리보기(켬은 FILL 1)
    "file": "description",               # 파일, 본문 줄
    "name": "code",                      # 코드 이름
    "issue": "tag",                      # 이슈, 이슈 본문·기록
    "decision": "call_split",            # 결정
    "report": "article",                 # 리포트
    "meeting": "mic",                    # 회의록 바로 가기
    "merge": "account_tree",             # 머지 큐 바로 가기
    "talk": "forum",                     # 대화
    "doc": "menu_book",                  # 문서 행·절 행(이슈 #2203 결정 15)
    "act": "arrow_right_alt",            # 관제소 화면(동작)
    "set": "tune",                       # 화면 목록의 설정 행(이슈 #20485 6-1)
    "url": "open_in_new",                # 붙여 넣은 주소
    "more": "expand_more",               # 더 보기·펼치기
    "recent_query": "history",           # 최근 찾은 말
    "note": "keyboard",                  # 자판 바꿔 찾음, 오타
    "stale": "warning_amber",            # 옛 색인, 색인 뒤짐
    "busy": "progress_activity",         # 찾는 중
    "failed": "report_problem",          # 갈래 실패
    "row_menu": "more_horiz",            # 폰 행 미리보기·열기
    "match_case": "match_case",          # 본문 거르기 칸 — 대소문자
    "match_word": "match_word",          # 본문 거르기 칸 — 낱말 단위
    "regex": "regular_expression",       # 본문 거르기 칸 — 정규식
}

# 결정 62 — 계획 작성 때 보유 목록 밖이던 7개. 폰트 재생성의 착수 조건이다.
NEW_IN_1409 = ("article", "code", "filter_list", "tag",
               "match_case", "match_word", "regular_expression")
