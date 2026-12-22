"""DB 작업대 팀 선택 플러그인(이슈 #20183) — 관제소 안의 Database 창(연결·메타데이터·데이터 보기).

- 이름은 `dbbench`, 화면 이름은 「DB」다. 꺼짐은 사이트 설정에 `[plugins] enabled` 목록이 있는 사이트에서만이다(설치 초안 `enabled = []`)
  — 그런 사이트는 그 목록에 `"dbbench"` 를 더해 켠다. `enabled` 키가 없는 사이트는(바깥 `plugins.path` 를 준 사이트도) 찾은 플러그인을
  켜되 `OFF_BY_DEFAULT` 파일이 든 것은 빼는데(그것은 목록에 적거나 `[plugins.<이름>] enabled = true` 로 켠다), 이 플러그인에는
  그 파일이 없어 켜진다(설계 3.2, `config.wanted_plugins`).
  JDK 17 이상과 JDBC 드라이버는 `<관제소>/plugins/dbbench/bin/dbbench-deps` 가 깐다(설정 값은 `[plugins.dbbench]`).
- 연결과 비밀번호는 `~/.watchdog/dbbench/`(env `WATCHDOG_DBBENCH_DIR`)에만 산다. 화면·응답·로그에는 「있음」 표지만 나간다.
- **등록(`register`)은 부작용이 없다** — 파일·폴더·프로세스·네트워크는 첫 API 요청 때만 손댄다. 이 모듈의 모든 모듈 이름은 `dbb_` 로 시작한다.
- DB 에 닿는 API 는 모두 폼 토큰 POST 다(`dbb_api.ROUTES` 16개, 응답 `dbb_api.CTYPE`). `query`·`read`·`update-row` 만 본문 상한이 1MiB 다.
- 작업대는 보는 저장소(#20179)를 따라간다(판 3) — 첫 저장소는 주소 `?repo=` → 보는 저장소(기기 쿠키) → 이 기기 localStorage 순이고, 사외 길은
  탭이 기억한 값, 없으면 「전체」다. 고르개를 바꾸면 화면 스크립트가 `wd:scope` 를 듣고 연결 목록을 다시 읽는다.
- 화면은 GET 둘이다 — 데이터 없는 셸 `dbb_page.PATH` 와 화면 스크립트 `dbb_page.JS_PATH`. 메뉴는 「이슈」 묶음의 관전 뒤, 단축 글자는 `e` — EdgeSquare `/db` 를 걷어 빈 글자를 잇는다(이슈 #20190).
"""
import dbb_api
import dbb_page


def register(reg):
    """라우트와 메뉴만 등록한다 — 다리는 첫 API 요청이 띄운다(`dbb_api.get_bridge` 는 만들기만 한다)."""
    reg.get(dbb_page.PATH, dbb_page.page)
    reg.get(dbb_page.JS_PATH, dbb_page.script)
    reg.menu("/issues", dbb_page.PATH, "DB", "database", after="/live", hotkey="e")
    reg.scope_follow(dbb_page.PATH, dbb_page.TITLE)      # 보는 저장소를 따라간다(판 3) — 첫 값은 `dbb_page.first_repo`, 바꿈은 화면 스크립트가 듣는다
    for path, fn, cap in dbb_api.ROUTES:
        reg.post(path, fn, resp="json", max_bytes=cap)
