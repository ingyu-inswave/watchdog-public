"""gitbench 팀 플러그인(이슈 #20182) — Git 화면(메뉴 「Git」): 저장소의 브랜치·커밋·차이를 보고, 가져오기·push·머지·pull·선택 업데이트를 한다.
쓰기는 늘 미리보기 → 실행이고 강제 인자는 없다 — 쓰기 안전 규칙 12개는 `README.md` 「쓰기 안전 규칙」, 정본은 설계 5.2.

라우트: `GET /gitbench`(화면), `GET /gitbench/api/repos`, `GET /gitbench/api/<키>/refs|favorites|deleted|log|commit/<sha>|diff/<sha>?path=`,
미리보기 `GET /gitbench/api/<키>/push-preview|merge-preview|pull-preview|update-preview|delete-preview|restore-preview`, 쓰기
`POST /gitbench/api/<키>/fetch|push|merge|pull|update-selected|favorite|delete-branch|restore-branch`(JSON 응답 — `favorite` 는
이 PC 의 로컬 파일만 쓴다, 브랜치 지우기·되살리기는 작업 폴더에서만이고 등록 저장소면 403). 메뉴 한 줄(「인프라」 그룹, 「저장소」 바로 뒤).
작업자 PC 의 저장소(키 `…@<PC>`)에는 됐는지 모르는 쓰기를 내는 `GET …/unsure` 와 그것을 가리는 `POST …/look` 이 더 있다(이슈 #20676).
POST 의 토큰 검사는 콘솔의 플러그인 POST 어댑터가 한다. 쓰기 동작을 더하면 `_WRITE_RE` 를 늘린다."""
import re

import gbfar
import gbpage

_WRITE_RE = re.compile(r"/gitbench/api/[^/]+/(?:fetch|push|merge|pull|update-selected|favorite|delete-branch|restore-branch|look)")


def _page(path, q, token=""):
    return 200, gbpage.render_page(q, token), None


def _api_get(path, q, token=""):
    return gbpage.api_get(path, q, token)


def _api_post(path, form, token=""):
    return gbpage.api_post(path, form, token)


def _is_write(path):
    """`/gitbench/api/<조각 하나>/<쓰기 동작>` 만 참 — 그 밖의 주소는 표가 모르는 주소(토큰 검사 전 404)다."""
    return _WRITE_RE.fullmatch(path) is not None


def register(reg):
    reg.get("/gitbench", _page)
    reg.prefix("/gitbench/api/", _api_get)
    reg.post_match(_is_write, _api_post, label="/gitbench/api/w:x/fetch", resp="json", max_bytes=256 * 1024)
    reg.menu("/infra", "/gitbench", "Git", "commit", after="/repos", hotkey="x")
    reg.far_read("bench", gbfar.answer)      # 관제소 PC 가 이 PC 의 저장소를 물을 때 이 PC 의 창구가 답한다(이슈 #20676)
    reg.far_do("bench", gbfar.do)            # 관제소 PC 가 이 PC 의 저장소에 쓰라고 시키면 이 PC 의 부탁의 자식이 돌린다
    reg.scope_skip("/gitbench")      # `?repo=<키>` 는 첫 저장소다 — 사외 길의 탭 범위(`repo=`)로 읽히지 않게(이슈 #20179 판 6)
