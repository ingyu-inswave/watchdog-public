import pytest
import desk
import stages
import ui

MENU = [("/", "지금", "radar"), ("/issues", "이슈", "sync"), ("/decisions", "결정", "call_split"),
        ("/merge", "머지 큐", "account_tree"), ("/code", "코드", "difference"), ("/docs", "문서", "description"),
        ("/sessions", "세션", "hourglass_top"), ("/secretary", "조수", "room_service"), ("/assist", "비서", "support_agent"),
        ("/meetings", "회의록", "mic")]

# 단계 지도 표(index.src.html MAP)의 줄마다 한 주소 — (주소, 단계, 부모, 꼴)
TABLE = [
    ("/issues/stuck", 2, "/issues", "stuck"),
    ("/issues/12", 2, "/issues", "issue"), ("/issues/12/talk", 2, "/issues", "talk"),
    ("/issues/12/report/3", 3, "/issues/12", "report"), ("/issues/12/file/9", 3, "/issues/12", "file"),
    ("/issues/12/split", 3, "/issues/12", "issue-doc"), ("/issues/12/summary", 3, "/issues/12", "issue-doc"),
    ("/issues/12/handoff", 3, "/issues/12", "issue-doc"), ("/issues/12/session", 3, "/issues/12", "issue-doc"),
    ("/issues/12/anything", 3, "/issues/12", "issue-doc"),
    ("/merge/40/gate", 2, "/merge", "gate"), ("/secretary/7", 2, "/secretary", "secretary"),
    ("/assist/chat", 2, "/assist", "assist-chat"), ("/assist/meet", 2, "/assist", "assist-meet"),
    ("/assist/meet/ev1", 2, "/assist", "assist-meet"),
    ("/ai/s/ab12cd34", 2, "/sessions", "session"),
    ("/docs/console/x.md", 2, "/docs", "doc"), ("/code/edge/main/blob/a.py", 2, "/code", "code"),
    ("/meetings/2026-12-10", 2, "/meetings", "menu-child"), ("/projects/5", 2, "/issues", "project"),
    ("/projects/gaon-wms", 2, "/issues", "project"), ("/projects/newer", 2, "/issues", "project"),
    ("/search", 2, "/issues", "search"), ("/river", 2, "/issues", "river"), ("/skyline", 2, "/issues", "skyline"), ("/secret/7", 2, "/decisions", "secret"),
    ("/customers/3", 3, "/projects", "customer"),
    ("/proof-ask/7", 2, "/decisions", "proof"),
    ("/photos/" + "a" * 32, 2, "/meetings", "photo"), ("/memos/20261210-101500-x", 2, "/meetings", "memo"),
]
APART = ["/issues/12/report/3/a/x.html", "/code/edge/main/preview/a.html", "/show/k1/proto.html",
         "/screen/s/" + "0" * 40 + "/i.png", "/offsite/x"]


@pytest.mark.parametrize("path,level,parent,kind", TABLE)
def test_table_rows(path, level, parent, kind):
    s = stages.of(path, MENU)
    assert (s.level, s.parent, s.kind) == (level, parent, kind)
    assert s.parent_label                                    # 빈 이름 없음


@pytest.mark.parametrize("path", ["/projects/new", "/projects/index.txt", "/projects/gaon-wms/brief", "/projects/gaon-wms/file", "/projects/gaon-wms/file/3"])
def test_only_the_project_itself_is_a_project(path):
    """폼을 받는 곳과 파일은 프로젝트 화면이 아니다."""
    assert stages.of(path, MENU).kind == "other"


def test_parent_labels_and_names():
    assert stages.of("/issues/12/report/3", MENU).parent_label == "#12 정보"
    assert stages.of("/issues/12", MENU).parent_label == "이슈"
    assert stages.of("/customers/3", MENU).parent_label == "고객과 프로젝트"
    assert stages.of("/ai/s/x", MENU).parent_label == "세션"
    assert stages.of("/issues/12", MENU).name == "#12 정보"
    assert stages.of("/issues/12/talk", MENU).name == "#12 대화"
    assert stages.of("/merge", MENU).name == "머지 큐"
    assert stages.of("/merge/40/gate", MENU).name == ""      # 화면 제목을 쓴다


def test_roots_are_level_one():
    for p, _l, _i in MENU:
        s = stages.of(p, MENU)
        assert (s.level, s.parent, s.parent_label, s.kind) == (1, "", "", "root")


@pytest.mark.parametrize("path", APART)
def test_apart_is_level_zero(path):
    assert stages.of(path, MENU) == stages.Stage(0, "", "", "", "apart")


def _browser_apart(path):
    import re
    return any(re.search(rx, path) for rx in stages.table(MENU, ["/issues"])["apart"])


ROOTS = ["/issues/12/report/3/a/", "/code/edge/main/preview/", "/show/k1/", "/screen/s/" + "0" * 40 + "/", "/offsite/"]


@pytest.mark.parametrize("path", APART + ROOTS + [r[0] for r in TABLE] + [
    "/show", "/show/k1", "/issues/12/report/3/a", "/code/edge/main/preview", "/screen/s/" + "0" * 40])
def test_browser_and_server_agree_on_apart(path):
    """칸 밖 문서인가를 서버(`of`)와 브라우저 표(`apart`)가 같게 가른다(이슈 #20827). 끝이 `/` 인 뿌리 주소에서 갈려, 폰 껍데기가 시안 폴더
    (`/show/<열쇠>/`)를 칸에 싣고 격리 문서라 못 읽자 「이 화면을 불러오지 못했다」로 지웠다."""
    assert _browser_apart(path) == (stages.of(path, MENU).kind == "apart")


def test_unknown_path_falls_back_to_home():
    s = stages.of("/confirm", MENU)
    assert (s.level, s.parent, s.kind) == (2, "/issues", "other")


def test_every_menu_screen_has_a_stage():
    """메뉴 화면 전부(실제 레일 모집단 — 내 메뉴·도구 모두·DRAWER_EXTRA·플러그인 메뉴·숨긴 화면)가 단계 1 이다."""
    rows = desk.menu_rows()
    assert len(rows) > 10
    for p, _l, _i in rows:
        assert stages.of(p, rows).level == 1, p


def test_chain_from_root():
    """깊은 진입 사슬(판 2 계획 11절) — 뿌리부터 자신까지, 많아야 셋. `/code/…` 는 뿌리와 자신만, 칸 밖 문서는 빈 사슬."""
    assert stages.chain("/issues/12/report/3", MENU) == ("/issues", "/issues/12", "/issues/12/report/3")
    assert stages.chain("/issues/12/talk", MENU) == ("/issues", "/issues/12/talk")
    assert stages.chain("/ai/s/x", MENU) == ("/sessions", "/ai/s/x")
    assert stages.chain("/customers/3", MENU) == ("/issues", "/projects", "/customers/3")
    assert stages.chain("/code/e/main/blob/a.py", MENU) == ("/code", "/code/e/main/blob/a.py")
    assert stages.chain("/merge", MENU) == ("/merge",)
    assert stages.chain("/show/k/p.html", MENU) == ()


# ── 토큰 사용량(이슈 #20436) — 메뉴 밖 화면의 부모는 메뉴 등록으로 ─────────────

CLAUDE = ("/infra/claude", "Claude 계정", "x")
DASH = ("/dashboard", "대시보드", "y")


@pytest.mark.parametrize("menu, parent, label", [
    (MENU + [DASH, CLAUDE], "/infra/claude", "Claude 계정"),
    (MENU + [DASH], "/dashboard", "대시보드"),
    (MENU, "/dashboard", "대시보드"),                      # 대시보드도 메뉴에 없으면 이름은 그 이름
])
def test_usage_parent_is_claude_menu_else_dashboard(menu, parent, label):
    assert stages.usage_parent(menu) == (parent, label)
    st = stages.of("/usage?issue=7&days=all#i7", menu)
    assert (st.level, st.parent, st.parent_label, st.kind) == (2, parent, label, "usage")
    assert stages.chain("/usage", menu) == (parent, "/usage")


@pytest.mark.parametrize("menu, parent", [(MENU + [DASH, CLAUDE], "/infra/claude"), (MENU + [DASH], "/dashboard")])
def test_usage_rule_in_browser_table_follows_the_same_parent(menu, parent):
    import re
    rules = [r for r in stages.table(menu, ["/issues"])["rules"] if re.search(r[0], "/usage")]
    assert [r[1:3] for r in rules] == [[2, parent]]
    assert not re.search(rules[0][0], "/usage/x")


def test_asks_is_a_menu_root_and_its_draft_is_one_below():
    """팀원 요청(이슈 #20494 판 2 Task 7) — `/asks` 는 이슈 묶음의 메뉴 칸(단계 1), 보내기 전 화면 `/asks/draft/<초안>` 은 그 아래 한 칸이다.
    브라우저 표도 같은 부모를 낸다."""
    rows = desk.menu_rows()
    assert stages.of("/asks", rows).level == 1
    st = stages.of("/asks/draft/41", rows)
    assert (st.level, st.parent, st.parent_label, st.kind) == (2, "/asks", "팀원 요청", "menu-child")
    assert stages.chain("/asks/draft/41", rows) == ("/asks", "/asks/draft/41")
    table = stages.table(rows, ["/issues"])
    assert table["roots"]["/asks"] == "menu"                         # 하단 탭 뿌리가 아니라 메뉴 칸이다


# ── 원본 응답(이슈 #20682) — 단계는 있지만 화면이 아니라 앱 안 단계로 못 연다 ─────────────

def _raw(path):
    import re
    return any(re.search(rx, path) for rx in stages.table(MENU, ["/issues"])["raw"])


def test_raw_covers_every_byte_route_of_the_server():
    """서버가 화면이 아니라 바이트를 내는 갈래의 주소는 모두 `raw` 다. 주소는 그 갈래의 해석기가 받는 꼴인지 먼저 잰다."""
    import codeview
    import console
    import docs_page
    import livediff
    import merge_queue
    assert console.file_view_ids("/issues/12/file/9") == (12, 9)
    assert console.file_img_ids("/issues/12/file/9/img") == (12, 9)
    assert console.file_media_ids("/issues/12/file/9/media") == (12, 9)
    assert console.parse_file_path("/issues/12/file/9/small") == (12, 9, "small")
    assert console.project_file_view_ids("/projects/edge/file/3") == ("edge", 3)
    assert merge_queue.parse_merge_path("/merge/40/log") == (40, "log")
    assert {"raw", "preview"} <= set(codeview.ACTIONS) and "raw" in livediff.ACTIONS
    assert not {".png", ".css"} & set(docs_page._CONSOLE_EXT)
    for path in ("/issues/12/file/9", "/issues/12/file/9/img", "/issues/12/file/9/media", "/issues/12/file/9/small", "/issues/12/talk/img",
                 "/projects/edge/file/3", "/merge/40/log", codeview.url("edge", "main", "raw", "a/b.png"),
                 codeview.url("edge", "main", "preview", "a/b.html"), livediff.url("wt1", "raw", "a/b.png").split("?")[0],
                 "/meetings/7/clip/a.wav", "/photos/" + "a" * 32 + "/2.jpg", "/photos/" + "a" * 32 + "/2s.jpg", "/docs/console/guide-img/x.png", "/docs/edge/a.css"):
        assert _raw(path), path


def test_raw_leaves_screens_alone():
    """화면은 `raw` 가 아니다 — 단계 지도 표의 화면 줄 전부(첨부 원본 줄만 뺀다)와 메뉴, 파일 이름이 비슷한 코드 화면."""
    screens = [p for p, _l, _p, kind in TABLE if kind != "file"] + [r[0] for r in MENU]
    for path in screens + ["/code/edge/main/blob/raw/a.png", "/code/edge/main/tree/preview", "/docs/console/a.html", "/docs/edge/v1.2/", "/meetings/7"]:
        assert not _raw(path), path
