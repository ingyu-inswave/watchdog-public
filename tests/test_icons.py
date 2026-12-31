"""아이콘 판(2026-08-14) — MSR 전환 그물.

크롬(내비·카드·버튼·알약)에 이모지가 되돌아오지 못하게 렌더 출력을 직접
스캔한다. 화살표(→ U+2192)·details 마커(▸▾)는 문장 부호라 대상 아님 —
스캔 범위에서 뺐다. 알림·로그(텍스트 채널)는 판 밖.

2026-08-15(이슈 #34) 두 번째 축 추가 — **폰트에 없는 이름**. self-host subset 에
빠진 ligature 는 빈칸이 아니라 글자 그대로 노출되는데(`account_tree` 가 "계보"
카드 제목에 그대로 떴다), 이모지 스캔은 그걸 못 본다. 소스 정적 스캔과 렌더
출력 스캔 두 겹으로 잡는다."""
import os
import re

import pytest

import console
import icon_scan
import memos
import meetings
import ui

EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF"
                   "\u2B00-\u2BFF\u2300-\u23FF\uFE0F]")


def test_nav_uses_ligature_names_not_emoji():
    for _p, _l, ic in ui.NAV:
        assert re.fullmatch(r"[a-z0-9_]+", ic), ic
    assert not EMOJI.search(str(ui.SUBNAV))


def test_icon_markup_and_pill_ic():
    assert ui.icon("delete") == '<span class="msr" aria-hidden="true">delete</span>'
    assert ui.icon("delete", fill=True) == '<span class="msr msr--fill" aria-hidden="true">delete</span>'
    assert '"msr" aria-hidden="true">check_circle</span> 완료' in ui.pill("ok", "완료", ic="check_circle")
    # ic 없는 기존 호출은 그대로 — 아이콘 없이 글자만
    assert ui.pill("ok", "완료") == '<span class="pill ok">완료</span>'


def test_rendered_chrome_has_no_emoji(monkeypatch, tmp_path):
    monkeypatch.setattr(memos, "MEMOS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "mt"))
    pages = [memos.render_list_page("tok"), meetings.render_list_page("tok"),
             ui.page("제목", "본문", active="/")]
    mid = memos.create_memo("본문", "t", "paste")
    pages.append(memos.render_detail_page(mid, "tok")[1])
    for html in pages:
        m = EMOJI.search(html)
        assert not m, f"이모지 잔존: {m.group()!r}"


# --- 축 ②: 폰트에 없는 이름 (이슈 #34) --------------------------------
# 매니페스트는 `bin/regen-msr-subset` 이 **출력 폰트에서 읽어** 쓴 목록이라,
# 게이트의 기준(폰트 보유분)과 재생성의 입력(소스 사용처)이 서로 다른 축이다 —
# 자기 입력으로 자기를 통과시키는 구조가 아니다.

# 마크업 스캔 규칙은 icon_scan 것을 그대로 쓴다 — 복제해 두면 이 커밋이 세운
# "규칙은 한 벌" 원칙이 테스트 쪽에서부터 깨진다.
RE_MSR_SPAN = icon_scan.RE_MARKUP


def test_scan_reads_the_web_scripts_too():
    """셸 JS 는 web/*.js 에 산다(이슈 #735). .py 만 훑으면 그 안의 아이콘이 재생성
    입력에서 빠지고, 폰트에서 떨어진 이름은 화면에 글자 그대로 뜬다."""
    assert "web/frag.js" in icon_scan.scan_sources().get("warning", set())


def test_icon_scan_sees_plugin_web_js(tmp_path):
    """플러그인 `web/` 의 .js 도 훑는다(판 B). 옛 걷기는 루트 바로 아래 `web` 만
    `.js` 로 봐서, 플러그인 web/ 이 처음 생기는 순간 모르는 아이콘 이름이 폰트
    검사 밖에서 화면에 글자 그대로 뜬다. 임시 루트에 심어 실제 plugins/ 는 안 건드린다."""
    web = tmp_path / "plugins" / "x" / "web"
    web.mkdir(parents=True)
    (web / "x.js").write_text('icon("not_a_real_icon_zz")\n', encoding="utf-8")
    # plugins/x/ 바로 아래(web 이 아닌 곳)의 .js 는 대상이 아니다.
    (tmp_path / "plugins" / "x" / "other.js").write_text(
        'icon("not_in_web_dir_zz")\n', encoding="utf-8")
    found = icon_scan.scan_sources(root=str(tmp_path), personal_root=None)
    assert found.get("not_a_real_icon_zz") == {os.path.join(
        "plugins", "x", "web", "x.js")}
    assert "not_in_web_dir_zz" not in found
    # 폰트에 없으니 게이트(test_every_icon_name_in_sources_exists_in_font)와 같은 판정이 빨강이다.
    assert "not_a_real_icon_zz" not in icon_scan.manifest_names()


def test_icon_scan_sees_personal_plugin_web_js(tmp_path):
    """개인 플러그인(`watchdog-personal/<이름>/web/`)도 같은 시야 안이다."""
    root = tmp_path / "wd"
    root.mkdir()
    web = tmp_path / "personal" / "y" / "web"
    web.mkdir(parents=True)
    (web / "y.js").write_text('icon("not_a_real_icon_yy")\n', encoding="utf-8")
    found = icon_scan.scan_sources(root=str(root),
                                   personal_root=str(tmp_path / "personal"))
    assert "not_a_real_icon_yy" in found



@pytest.mark.parametrize("place", [".claude/worktrees", ".worktrees"])
def test_icon_scan_skips_worktree_dir(tmp_path, place):
    """관제소가 레포 뿌리면 `.claude/worktrees/`·`.worktrees/` 가 트리 안에 생긴다(이슈 #2294 판 A·#20536) — 남의 판 사본은 걷지 않는다."""
    wt = tmp_path / place / "w1"
    wt.mkdir(parents=True)
    (wt / "x.py").write_text('ui.icon("not_a_real_icon_wt")\n', encoding="utf-8")
    (tmp_path / "y.py").write_text('ui.icon("not_a_real_icon_root")\n', encoding="utf-8")
    found = icon_scan.scan_sources(root=str(tmp_path), personal_root=None)
    assert "not_a_real_icon_root" in found and "not_a_real_icon_wt" not in found


def test_icon_scan_personal_default_is_config_personal_src():
    """기본 개인 자리는 `config.PERSONAL_SRC` 다 — 형제 글자를 다시 짓지 않는다(빈 값이면 건너뛴다)."""
    import config
    assert icon_scan.PERSONAL == config.PERSONAL_SRC


def test_icon_scan_sees_personal_plugin_py(tmp_path):
    """개인 플러그인의 .py 도 본다(판 B — mangru 화면이 옮겨 간 자리). 루트 걷기는 관제소 안만
    돌아서, 안 보면 `ui.icon("…")` 을 쓴 개인 화면의 이름이 재생성 입력에서 빠진다. tests/ 는 밖이다."""
    root = tmp_path / "wd"
    root.mkdir()
    plug = tmp_path / "personal" / "z"
    (plug / "tests").mkdir(parents=True)
    (plug / "z.py").write_text('ui.icon("not_a_real_icon_pz")\n', encoding="utf-8")
    (plug / "tests" / "test_z.py").write_text('icon("not_in_tests_zz")\n', encoding="utf-8")
    (plug / "other.js").write_text('icon("not_in_web_dir_pz")\n', encoding="utf-8")
    found = icon_scan.scan_sources(root=str(root), personal_root=str(tmp_path / "personal"))
    assert found.get("not_a_real_icon_pz") == {os.path.join("watchdog-personal", "z", "z.py")}
    assert "not_in_tests_zz" not in found and "not_in_web_dir_pz" not in found


def test_real_scan_sees_the_mangru_screens():
    """실제 개인 트리 — mangru 의 세션 화면이 쓰는 이름이 시야에 있다. 개인 트리가 없는 사본은 건너뛴다."""
    from helpers import skip_without_personal
    skip_without_personal("mangru", "ai_sessions.py")
    assert os.path.join("watchdog-personal", "mangru", "ai_sessions.py") in (
        icon_scan.scan_sources().get("area_chart", set()))

def test_icon_scan_tolerates_missing_personal_dir(tmp_path):
    found = icon_scan.scan_sources(root=str(tmp_path),
                                   personal_root=str(tmp_path / "nope"))
    assert "<상수 테이블>" in {r for v in found.values() for r in v}


def test_web_file_lists_include_plugin_web_dirs(tmp_path):
    """`web_js_files()`·`web_css_files()` 가 `plugins/*/web/` 와 개인 `web/` 을 더한다."""
    import helpers
    roots = [tmp_path / "plugins", tmp_path / "personal"]
    assert helpers.plugin_web_dirs(roots=roots) == []     # 없어도 조용하다
    (tmp_path / "plugins" / "a" / "web").mkdir(parents=True)
    (tmp_path / "personal" / "b" / "web").mkdir(parents=True)
    assert helpers.plugin_web_dirs(roots=roots) == [
        tmp_path / "plugins" / "a" / "web",
        tmp_path / "personal" / "b" / "web"]


def test_every_icon_name_in_sources_exists_in_font():
    have = icon_scan.manifest_names()
    used = icon_scan.scan_sources()
    missing = {n: sorted(v) for n, v in used.items() if n not in have}
    assert not missing, (
        f"폰트에 없는 아이콘 이름 — 화면에 글자 그대로 뜬다: {missing}\n"
        "이름을 폰트 안의 것으로 바꾸거나 bin/regen-msr-subset 으로 폰트를 다시 만들어라.")


def test_batch_state_icons_are_held():
    """배치 화면·설정 카드의 상태 아이콘(이슈 #20223 r3 판단 66·67·79) — `toggle_on` 은 판 1 에서 폰트를 다시 만들어 넣었다."""
    assert {"toggle_on", "schedule", "pause_circle", "check_circle", "play_circle", "check",
            "report_problem"} <= icon_scan.manifest_names()


def test_picture_screens_keep_their_action_icons():
    """이슈 둘레, 최근 2주, 전체 지도의 「이 화면」 아이콘은 튜플에만 있다 — 모으기가 놓치면 다음 폰트 재생성 뒤 단추에 글자가 찍힌다(이슈 #20806)."""
    import around_page
    import map_page
    import river_page
    assert {act[2] for act in (*around_page.ACTS, *river_page.ACTS, *map_page.ACTS)} <= set(icon_scan.scan_sources())


def test_rendered_pages_use_only_font_backed_icon_names(monkeypatch, tmp_path):
    """정적 스캔이 못 보는 자리(상수 테이블·f-string 조립)를 렌더 출력으로 훑는다.

    전 화면이 아니라 **아이콘 이름이 리터럴로 안 박히는 화면**을 고른 것이다:
    계보 카드(account_tree·arrow_right_alt 가 실제로 깨졌던 자리)와 화면 타일(`ui.SUBNAV` 순회).
    워크스페이스 타일은 home 플러그인 조각이라(이슈 #1051) home tests 가 잰다."""
    import flow_view
    import issues
    import tracker
    monkeypatch.setattr(memos, "MEMOS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "mt"))

    conn = tracker.connect()
    try:
        for kind in ("urgent", "dated", "unblock", "normal"):
            tracker.create(conn, f"{kind} 표본", kind=kind,
                           requester="김책임", channel="메일", size="M")
        parent = tracker.create(conn, "시작점", size="M")
        child = tracker.create(conn, "후속1", parent_id=parent, size="M")
    finally:
        conn.close()

    import keys_page
    import made_view
    import delegate_view
    import dashboard_page
    import repos_page
    import showpage
    pages = [made_view.render_page({"view": ["made"]}, token="tok"),
             issues.render_issue_detail("tok", child)[1],
             flow_view.render_page("tok", added=1),     # 차례별 쪽 — 옛 「지금」의 담김 토스트가 옮겨 왔다(#20145 판 2)
             console.all_screens_fold(),
             memos.render_list_page("tok"),
             meetings.render_list_page("tok"),
             keys_page.render_page("t"),
             delegate_view.render_page("tok"),          # 맡길 거리(이슈 #1228) — outbox·snooze 를 처음 쓴다
             dashboard_page.render_page("tok"),         # 대시보드 뼈대(이슈 #2386) — 로딩 아이콘
             dashboard_page.render_body({}),            # 대시보드 본문 — 판정 아이콘 표
             repos_page.render_page("tok"),             # 저장소(이슈 #20028) — 메뉴 아이콘 source
             showpage.render_page("tok"),               # 보여 주는 화면(이슈 #20059) — 메뉴 아이콘 image
             ui.page("제목", "본문", active="/")]
    have = icon_scan.manifest_names()
    for html in pages:
        bad = sorted({n for n in RE_MSR_SPAN.findall(html) if n not in have})
        assert not bad, f"폰트에 없는 이름이 렌더됐다: {bad}"


def test_font_bytes_and_cache_buster_match_manifest():
    """폰트 바이트 ↔ 매니페스트 헤더 ↔ 공통 CSS(web/shell.css) `?v=` 삼자 결속.

    **fontTools 없이 도는 유일한 결속이라 이게 본 게이트다** — 이름 목록만 보는
    검사는 매니페스트를 손으로 늘리고 폰트를 안 고친 조합을 fontTools 없는
    머신에서 통과시킨다(독립 리뷰 I5 실측: 7 passed, 1 skipped)."""
    sha = icon_scan.font_sha()
    assert icon_scan.manifest_font_sha() == sha, (
        "매니페스트가 배포 폰트와 다른 폰트에서 나왔다 — bin/regen-msr-subset 재실행")
    assert f"?v={sha[:10]}" in ui.CSS, (
        "@font-face ?v= 가 폰트와 어긋난다 — 폰이 immutable 30일 캐시로 옛 폰트를 쓴다")


def test_regen_rewrites_the_file_the_console_serves():
    """재생성 도구 4단계가 `?v=` 를 고치는 파일이 **콘솔이 실제로 서빙하는 CSS** 이고,
    그 안에서 정확히 한 자리를 잡는다(이슈 #738 리뷰 Important).

    공통 CSS 가 ui.py 에서 web/shell.css 로 옮겨 가자 도구는 옛 자리(ui.py)를 열어
    0건에서 멈췄다 — 폰트와 매니페스트를 **이미 바꾼 뒤**라 반쯤 바뀐 상태가 남는다.
    fontTools 없이 끝까지 도는 테스트가 없어 경로와 정규식을 따로 잰다."""
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "bin", "regen-msr-subset")
    loader = importlib.machinery.SourceFileLoader("regen_msr_subset", path)
    spec = importlib.util.spec_from_loader("regen_msr_subset", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)                     # main() 은 __main__ 일 때만 돈다
    with open(mod.CSS_FILE, encoding="utf-8", newline="") as f:
        css = f.read()
    assert css == ui.CSS, "도구가 고치는 파일이 콘솔이 싣는 공통 CSS 가 아니다"
    assert len(mod.FONT_SRC_RE.findall(css)) == 1


def test_manifest_matches_shipped_font():
    """매니페스트가 폰트보다 앞서 나가지 않는지 — fontTools 있는 머신에서만.

    없는 머신(상주 서버·CI)에서 통째로 건너뛰지 않게 skip 사유를 남긴다."""
    import pytest
    try:
        have = icon_scan.font_ligatures()
    except ImportError:
        pytest.skip("fontTools 없음 — 재생성 머신에서만 도는 드리프트 검사")
    assert have == icon_scan.manifest_names()


def test_asset_route_serves_font_with_allowlist():
    data = console._asset_bytes("msr.woff2")
    assert data is not None and data[:4] == b"wOF2"       # woff2 매직
    assert console._asset_bytes("LICENSE") is None        # 허용 목록 밖
    assert console._asset_bytes("../ui.py") is None
    assert console._asset_bytes("") is None


def test_issues_today_pages_have_no_emoji(monkeypatch, tmp_path):
    """아이콘 밀도가 가장 높은 두 화면까지 스캔 확장(독립 리뷰 Minor 권고) —
    4개 kind 뱃지·요청자·토스트·triage 섹션이 모두 렌더된 상태로 훑는다."""
    import flow_view
    import issues
    import tracker
    conn = tracker.connect()
    try:
        for kind in ("urgent", "dated", "unblock", "normal"):
            tracker.create(conn, f"{kind} 표본", kind=kind,
                           requester="김책임", channel="메일", size="M")
    finally:
        conn.close()
    import keys_page
    import made_view
    pages = [made_view.render_page({"view": ["made"]}, token="tok"),
             flow_view.render_page("tok", added=1),
             keys_page.render_page("t")]
    for html in pages:
        m = EMOJI.search(html)
        assert not m, f"이모지 잔존: {m.group()!r}"
