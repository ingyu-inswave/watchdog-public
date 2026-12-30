"""설치형 앱(이슈 #716, 창 정책은 #776) — 관제소를 앱 창으로 여는 manifest 의 그물.

이 파일이 재는 것은 *manifest 가 있나*가 아니라 **창을 여는 방식을 정하는 두
필드가 살아 있나**다: `display:standalone`(주소창 없는 앱 창) 과
`launch_handler:navigate-new`(링크마다 새 앱 창). 뒤엣것이 `navigate-existing`
으로 돌아가도 설치는 되고 화면도 멀쩡해서 사람 눈으로는 회귀를 못 본다 — 링크를
연 순간 보고 있던 화면이 그 링크로 바뀌어 사라져야 비로소 드러난다."""
import json
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402
from urllib.request import urlopen  # noqa: E402

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "assets")


def _get(c, path):
    port = c.srv.server_address[1]
    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=30) as r:
        return r.status, dict(r.headers), r.read()


def test_manifest_is_served_as_a_manifest():
    """Content-Type 이 틀리면 브라우저가 manifest 로 안 읽는다 — 설치 항목이
    조용히 사라지고 화면은 멀쩡하다."""
    with LiveConsole() as c:
        code, headers, body = _get(c, ui.MANIFEST_URL)
    assert code == 200
    assert headers["Content-Type"] == "application/manifest+json"
    assert json.loads(body.decode())["name"] == ui.BRAND


def test_manifest_opens_each_link_in_its_own_app_window():
    """`navigate-existing` 이면 링크가 이미 뜬 창을 그 주소로 옮겨, 보던 화면이
    말없이 사라진다(#776 사용자 관찰). code-server 처럼 링크마다 창을 따로 연다 —
    창이 쌓이는 것은 그 대가로 택했다."""
    m = ui.MANIFEST
    assert m["display"] == "standalone"
    assert m["launch_handler"]["client_mode"] == "navigate-new"


def test_manifest_carries_a_stable_id():
    """id 는 기본값(= `start_url`)을 명시해 둔 못이다.

    정체성의 폴백이 manifest URL 이 아니라 `start_url` 이라 오늘은 없어도 같지만,
    뒷날 `start_url` 을 옮기면 정체성이 따라 움직여 설치본이 하나 더 생기고 링크
    설정은 옛 앱에 남는다. 그 세 값이 함께 움직이는지를 여기서 묶어 둔다."""
    assert ui.MANIFEST["id"] == "/"
    assert ui.MANIFEST["scope"] == "/" and ui.MANIFEST["start_url"] == "/"


def test_shortcuts_follow_the_nav_instead_of_a_second_hand_written_list():
    """같은 목록을 두 곳에 적으면 갈린다 — 화면을 하나 늘린 날 앱 바로가기만
    옛 목록으로 남는 자리다. 첫 칸은 조수이고 그 뒤 셋이다(이슈 #20111 판 3 시안 결정 39) — 넷째 NAV 칸(시스템)이 빠진다."""
    got = [(s["name"], s["url"]) for s in ui.MANIFEST["shortcuts"]]
    assert got == [("조수", "/secretary")] + [(label, path) for path, label, _ic in ui.NAV][:3]
    # 「지금」(`/`)이 메뉴에서 빠져도(#20145 판 2) 넷이다 — `/` 는 start_url 이라 바로가기에 서지 않는다
    assert len(got) == 4 and all(url != "/" for _n, url in got)


@pytest.fixture
def voice():
    ui.set_voice(True)
    yield
    ui.set_voice(False)


def test_voice_adds_the_second_shortcut_and_drops_one_of_my_menu(voice):
    """음성을 받을 수 있으면 조수 다음에 「음성 메시지 — 조수」가 서고 내 메뉴 칸은 둘이 된다(이슈 #20347, 시안 판단 54)."""
    got = [(s["name"], s["url"]) for s in ui.MANIFEST["shortcuts"]]
    assert got == [("조수", "/secretary"), ("음성 메시지 — 조수", "/secretary?voice=1")] + [(label, path) for path, label, _ic in ui.NAV][:2]
    assert [s["url"] for s in ui.manifest("/wd")["shortcuts"]][:2] == ["/wd/secretary", "/wd/secretary?voice=1"]
    assert _manifest_of(ui.MANIFEST_URL)["shortcuts"] == ui.MANIFEST["shortcuts"]


def test_set_voice_off_restores_and_repeats_do_nothing():
    off = [s["url"] for s in ui.MANIFEST["shortcuts"]]
    url = ui.MANIFEST_URL
    ui.set_voice(False)
    assert ui.MANIFEST_URL == url
    try:
        ui.set_voice(True)
        on = ui.MANIFEST_URL
        m = ui.MANIFEST
        ui.set_voice(True)
        assert ui.MANIFEST is m and ui.MANIFEST_URL == on != url
    finally:
        ui.set_voice(False)
    assert [s["url"] for s in ui.MANIFEST["shortcuts"]] == off and ui.MANIFEST_URL == url


def test_icons_are_served_and_are_the_size_they_claim():
    """선언한 크기와 실제 파일이 어긋나면 설치가 거부되거나 흐린 아이콘이
    깔린다. 파일을 열어 **픽셀을 직접 읽는다** — 이름은 거짓말할 수 있다."""
    _assert_icons_match(ui.manifest("")["icons"])


def _assert_icons_match(icons):
    declared = {i["src"]: i["sizes"] for i in icons}
    assert len(declared) == 3
    for src, sizes in declared.items():
        name = src[len("/assets/"):]
        assert name in console.ASSET_STATIC, src
        with open(os.path.join(ASSETS, name), "rb") as f:
            data = f.read()
        assert data, src
        if sizes == "any":
            assert data.lstrip().startswith(b"<svg"), src
            continue
        assert data[:8] == b"\x89PNG\r\n\x1a\n", src
        w, h = struct.unpack(">II", data[16:24])
        assert f"{w}x{h}" == sizes, (src, w, h)


def test_icons_answer_over_http_too():
    """ASSET_STATIC 에 이름만 올리고 파일을 안 옮기면 404 다 — manifest 는
    멀쩡히 열리고 아이콘만 빈다."""
    with LiveConsole() as c:
        for i in ui.manifest("")["icons"]:
            code, headers, body = _get(c, i["src"])
            assert code == 200 and len(body) > 0, i["src"]
            assert headers["Content-Type"] == i["type"], i["src"]


def test_page_links_the_manifest_and_an_icon():
    """head 에 안 걸리면 manifest 가 있어도 아무도 안 읽는다."""
    html = ui.page("t", "<p>x</p>")
    assert f'<link rel="manifest" href="{ui.MANIFEST_URL}">' in html
    assert f'<link rel="icon" href="{ui.ICON_SVG}">' in html


def test_theme_color_is_declared_for_both_schemes():
    """앱 창 색은 시스템 테마를 따라야 한다 — 한 값만 두면 다크 화면 위에
    밝은 머리띠가 남는다."""
    html = ui.page("t", "<p>x</p>")
    assert 'media="(prefers-color-scheme:light)"' in html
    assert 'media="(prefers-color-scheme:dark)"' in html


def test_theme_color_follows_a_terminal_theme():
    """터미널 테마를 고르면 앱 창 색은 그 팔레트 바탕 한 줄이다(이슈 #20317) — OS 질의 두 줄이 남으면 고른 색과 싸운다."""
    import view
    ui.bind_request_view(dict(view.factory(), theme="term-paper"))
    try:
        html = ui.page("t", "<p>x</p>")
    finally:
        ui.clear_request_view()
    assert f'<meta name="theme-color" content="{view.SURFACE["term-paper"]}">' in html
    assert 'media="(prefers-color-scheme' not in html.split("<body")[0]


# ── 개인 콘솔의 이름·아이콘·창 색(이슈 #1263 — 팀 모드 갈래는 #2294 에서 걷었다) ─────────────

def test_personal_page_is_unchanged():
    html = ui.page("지금", "<p>x</p>")
    assert "<title>관제소 · 지금</title>" in html
    assert f'<link rel="icon" href="{ui.ICON_SVG}">' in html
    assert 'content="#f6f7f9"' in html and 'content="#0f1216"' in html
    assert "팀 관제소" not in html


def test_manifest_names_the_installed_app():
    """설치 앱은 작업 표시줄·Alt-Tab 에서 manifest 이름과 아이콘으로만 보인다."""
    mine = ui.manifest("")
    assert (mine["name"], mine["short_name"]) == ("관제소", "관제소")
    assert mine["id"] == "/"


def test_policy_script_writes_the_field_names_chrome_actually_reads():
    """필드명을 잘못 적으면 Chrome 은 **조용히 무시한다** — 정책 파일은 멀쩡히
    있고 앱만 안 깔린다. 스크립트가 만드는 JSON 의 이름을 직접 센다."""
    src = open(os.path.join(os.path.dirname(ASSETS), "bin",
                            "install-console-app"), encoding="utf-8").read()
    body = src[src.index("import json"):]          # 주석이 아니라 heredoc 본문만
    for field in ("WebAppInstallForceList", "default_launch_container",
                  "create_desktop_shortcut", "DefaultBrowserSettingEnabled"):
        assert f'"{field}"' in body, field
    assert '"window"' in body, "창 모드가 아니면 탭으로 열려 고치려던 게 그대로다"
    # xdg 핸들러가 http·https 를 가져가면 Chrome 은 자기가 기본이 아니라고 매번 묻는다 —
    # 그 버튼 한 번이 mimeapps.list 를 되돌려 핸들러를 조용히 뺀다(노트북 실측).
    assert '"DefaultBrowserSettingEnabled": False' in body


def test_every_served_asset_is_also_copied_by_the_deploy_script():
    """서빙 목록(`console.ASSET_STATIC`)과 복사 목록(deploy-console 의 배열)은
    **다른 두 목록**이다. 서빙에만 올리고 복사를 빠뜨리면 배포본에서 404 인데,
    그 사실은 배포를 돌려야만 드러난다 — 여기서 먼저 센다."""
    src = open(os.path.join(os.path.dirname(ASSETS), "bin", "deploy-console"),
               encoding="utf-8").read()
    arr = src[src.index("static_assets=("):src.index(")", src.index("static_assets=("))]
    missing = [n for n in console.ASSET_STATIC if f"assets/{n}" not in arr]
    assert not missing, f"복사 목록에 없다: {missing}"


# ── xdg 핸들러(이슈 #718) ────────────────────────────────────────────────
# Chrome 의 링크 캡처는 밖에서 오는 xdg-open 을 안 잡았다(스위치·flag·재시작
# 다 해도 탭 — 2026-09-21 실측). 그래서 xdg 층에서 갈라 보낸다. 아래는 그
# 갈림의 그물이다 — 관제소 주소만 앱으로, 나머지는 손대지 않고 Chrome 으로.

def _handler():
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(ASSETS), "bin", "console-app-open")
    loader = importlib.machinery.SourceFileLoader("console_app_open", path)
    spec = importlib.util.spec_from_loader("console_app_open", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


ORIGIN = "https://192.0.2.8:8097"
# 옛 http 관제소 주소 — 핸들러는 origin 의 http 쌍을 고쳐 쓴다(`to_https`).
LEGACY = "http://" + ORIGIN[len("https://"):]
APP_ID = "fmcpmdgpamifblgbmfehphdkcpbfpfpk"


def test_handler_sends_console_urls_to_the_app_and_nothing_else():
    """앱 발사는 `--app-id` + 바로가기용 URL 인자다 — 그 둘이 있어야 링크가
    탭이 아니라 앱 창으로 간다(직접 발사 실측). 다른 주소는
    Chrome 에 그대로 넘긴다 — 여기서 한 글자라도 바꾸면 모든 http 링크가 깨진다."""
    h = _handler()
    assert h.route(ORIGIN + "/issues/718", ORIGIN, APP_ID) == [
        "google-chrome", f"--app-id={APP_ID}",
        f"--app-launch-url-for-shortcuts-menu-item={ORIGIN}/issues/718"]
    assert h.route(ORIGIN, ORIGIN, APP_ID)[1] == f"--app-id={APP_ID}"
    assert h.route("https://example.com/x", ORIGIN, APP_ID) == [
        "google-chrome", "https://example.com/x"]


def test_handler_does_not_swallow_neighbour_ports_by_prefix():
    """`:8097` 이 `:80971` 의 접두라서 접두 비교면 다른 포트가 앱으로 끌려간다.
    터미널(8098)·미리보기(8100)도 같은 호스트다 — 그건 앱 밖이어야 한다."""
    h = _handler()
    for url in (ORIGIN + "1/x", "https://192.0.2.8:8098/", "https://192.0.2.8:8100/p"):
        assert h.route(url, ORIGIN, APP_ID) == ["google-chrome", url], url


def test_handler_falls_back_to_a_tab_when_the_app_is_not_installed_yet():
    """id 를 못 찾는 상태(정책은 깔렸는데 Chrome 이 아직 앱을 안 만든 사이)에
    링크가 아예 안 열리면 그게 더 큰 사고다 — 탭으로라도 연다."""
    h = _handler()
    assert h.route(ORIGIN + "/issues", ORIGIN, None) == ["google-chrome", ORIGIN + "/issues"]


def test_handler_pins_the_profile_on_both_branches():
    """프로필이 둘이고 시작 시 선택창이 켜진 머신(노트북)에선 프로필 없는 발사가
    선택창에 묻혀 아무것도 안 뜬다(2026-09-21 실측 — example.com 탭이 사라졌다).
    앱 창도 탭도 앱이 깔린 그 프로필로 못 박는다. 값에 공백이 있어도 argv 한 칸이다."""
    h = _handler()
    assert h.route(ORIGIN + "/issues", ORIGIN, APP_ID, "Profile 1") == [
        "google-chrome", "--profile-directory=Profile 1", f"--app-id={APP_ID}",
        f"--app-launch-url-for-shortcuts-menu-item={ORIGIN}/issues"]
    assert h.route("http://example.com", ORIGIN, APP_ID, "Profile 1") == [
        "google-chrome", "--profile-directory=Profile 1", "http://example.com"]
    assert h.route("http://example.com", ORIGIN, None, None) == [
        "google-chrome", "http://example.com"]


def test_handler_reads_the_profile_in_both_quoting_styles(tmp_path):
    """Chrome 은 값에 공백이 있으면 인자를 통째로 따옴표로 싼다 — 타워는
    `--profile-directory=Default`, 노트북은 `"--profile-directory=Profile 1"`.
    한쪽만 맞추면 다른 머신에서 프로필이 None 으로 떨어져 선택창이 돌아온다."""
    h = _handler()
    (tmp_path / f"chrome-{APP_ID}-Profile_1.desktop").write_text(
        "[Desktop Entry]\nExec=/opt/google/chrome/google-chrome "
        f"\"--profile-directory=Profile 1\" --app-id={APP_ID}\n"
        f"[Desktop Action --]\nExec=x --app-id={APP_ID} "
        f"--app-launch-url-for-shortcuts-menu-item={ORIGIN}/issues\n", encoding="utf-8")
    assert h.find_app(ORIGIN, str(tmp_path)) == (APP_ID, "Profile 1")
    (tmp_path / f"chrome-{APP_ID}-Profile_1.desktop").unlink()
    (tmp_path / f"chrome-{APP_ID}-Default.desktop").write_text(
        f"[Desktop Entry]\nExec=google-chrome --profile-directory=Default --app-id={APP_ID}\n"
        f"[Desktop Action --]\nExec=x --app-launch-url-for-shortcuts-menu-item={ORIGIN}/i\n",
        encoding="utf-8")
    assert h.find_app(ORIGIN, str(tmp_path)) == (APP_ID, "Default")


def test_handler_reads_the_app_id_from_chromes_own_shortcut(tmp_path):
    """id 는 해시로 재현하지 않고 Chrome 이 만든 바로가기에서 읽는다 — 그리고
    origin 이 든 파일만 본다. 다른 설치형 앱의 바로가기(`chrome-<다른id>-…`)를
    먼저 집으면 관제소 링크가 엉뚱한 앱으로 간다."""
    h = _handler()
    other = "hfepnalmmmiadcmbkkccfdgoedmaaead"
    (tmp_path / f"chrome-{other}-Profile_1.desktop").write_text(
        f"[Desktop Entry]\nExec=google-chrome --app-id={other}\n", encoding="utf-8")
    assert h.find_app(ORIGIN, str(tmp_path)) == (None, None)
    (tmp_path / f"chrome-{APP_ID}-Default.desktop").write_text(
        "[Desktop Entry]\nName=관제소\n"
        f"Exec=google-chrome --profile-directory=Default --app-id={APP_ID}\n"
        "[Desktop Action --]\n"
        f"Exec=google-chrome --app-id={APP_ID} "
        f"--app-launch-url-for-shortcuts-menu-item={ORIGIN}/issues\n", encoding="utf-8")
    assert h.find_app(ORIGIN, str(tmp_path))[0] == APP_ID


def test_handler_rewrites_legacy_http_console_urls_into_the_app():
    """지난 알림·기록 문서 속 옛 http 관제소 링크(#732) — 탭으로 보내 308 을 받게
    하면 앱으로 안 넘어간다(#718 실측: 밖에서 오는 발사는 캡처가 안 잡는다).
    그래서 https 로 고쳐 쓴 뒤 앱으로 보낸다."""
    h = _handler()
    old = LEGACY
    assert h.to_https(old + "/issues/732", ORIGIN) == ORIGIN + "/issues/732"
    assert h.to_https(old, ORIGIN) == ORIGIN
    for u in (old + "1/x", old[:-len("8097")] + "8098/", "http://example.com/"):
        assert h.to_https(u, ORIGIN) == u, u
    assert h.route(h.to_https(old + "/infra", ORIGIN), ORIGIN, APP_ID) == [
        "google-chrome", f"--app-id={APP_ID}",
        f"--app-launch-url-for-shortcuts-menu-item={ORIGIN}/infra"]


def test_handler_leaves_other_https_as_chrome_would():
    """https 도 이 핸들러가 받는다(#732 D5). 관제소가 아닌 https 는 `google-chrome.desktop`
    이 하던 대로 — **프로필을 박지 않는다**(노트북 프로필 둘에서 모든 https 가 앱
    프로필로 끌려가면 「지금처럼」이 깨진다). http 는 #718 대로 앱 프로필이다."""
    h = _handler()
    for u in ("https://example.com/x", "https://192.0.2.8:8098/", "https://192.0.2.8:8100/p"):
        assert h.route(u, ORIGIN, APP_ID, "Profile 1") == ["google-chrome", u], u
    assert h.route("http://example.com", ORIGIN, APP_ID, "Profile 1") == [
        "google-chrome", "--profile-directory=Profile 1", "http://example.com"]


def test_main_calls_to_https_before_finding_the_app(monkeypatch):
    """`main` 이 실제로 `to_https` 를 부르는지 — `to_https`·`route` 각자의 단위
    테스트는 `main` 안 `url = to_https(url, origin)` 배선줄을 지워도 여전히
    초록이다(각자 직접 부르니까). `main` 을 통째로 불러야 그 배선이 빠진 회귀를
    잡는다(#732 M-1, 원장 L113)."""
    h = _handler()
    legacy = LEGACY + "/issues/732"
    monkeypatch.setattr(h, "find_app", lambda *a, **k: (APP_ID, None))
    ran = []
    monkeypatch.setattr(h.os, "execvp", lambda f, argv: ran.append(argv))
    h.main(["console-app-open", "--origin", ORIGIN, legacy])
    assert ran == [["google-chrome", f"--app-id={APP_ID}",
                    f"--app-launch-url-for-shortcuts-menu-item={ORIGIN}/issues/732"]]


def test_handler_falls_back_to_chrome_when_anything_raises(monkeypatch):
    """이제 모든 웹 링크가 이 스크립트를 지난다 — 여기서 죽으면 링크 전체가 안 열린다.
    무엇이 틀렸든 **원래 argv URL 그대로**(변환된 `url` 이 아니다)를 Chrome 에
    넘긴다 — `to_https` 가 손대지 않는 주소로 재면 원본과 변환값이 우연히 같아
    `cmd = [CHROME, argv[3]]` 이 `cmd = [CHROME, url]` 로 바뀌어도 안 잡힌다.
    그래서 `to_https` 가 실제로 고쳐 쓰는 옛 http 주소로 잰다. 예외도 한 자리
    (`find_app`)만 지르면 그 자리만 우연히 낙법을 탈 수 있어, 서로 다른 타입 둘을
    서로 다른 자리(`find_app`·`route`)에서 지른다."""
    h = _handler()
    legacy = LEGACY + "/issues/732"

    ran = []
    monkeypatch.setattr(h, "find_app", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(h.os, "execvp", lambda f, argv: ran.append(argv))
    h.main(["console-app-open", "--origin", ORIGIN, legacy])
    assert ran == [["google-chrome", legacy]]

    ran.clear()
    monkeypatch.setattr(h, "find_app", lambda *a, **k: (APP_ID, None))
    def _boom(*a, **k):
        raise KeyError("route 자리에서 나는 다른 타입")
    monkeypatch.setattr(h, "route", _boom)
    h.main(["console-app-open", "--origin", ORIGIN, legacy])
    assert ran == [["google-chrome", legacy]]


def test_install_script_registers_both_schemes_and_remove_restores_each():
    """http·https 둘 다 건다(#732 D5). 이전 기본 앱은 스킴별로 적고 `--remove` 가
    스킴별로 되돌린다. 옛 설치본의 `X-ESQ-Previous-Handler=`(http 전용)는 http 값으로
    읽는다. 정책에서 보안 예외는 빠진다(https 라 필요 없다)."""
    src = open(os.path.join(os.path.dirname(ASSETS), "bin", "install-console-app"),
               encoding="utf-8").read()
    assert "x-scheme-handler/http" in src and "x-scheme-handler/https" in src
    assert "MimeType=x-scheme-handler/http;x-scheme-handler/https;" in src
    assert "X-ESQ-Previous-Handler-http=" in src and "X-ESQ-Previous-Handler-https=" in src
    assert "s/^X-ESQ-Previous-Handler=//p" in src          # 옛 설치본 호환(http)
    assert "OverrideSecurityRestrictionsOnInsecureOrigin" not in src
    assert '"DefaultBrowserSettingEnabled": False' in src
    assert 'install -m 755 -- "$HANDLER_SRC" "$HANDLER_BIN"' in src
    assert "https://?*" in src                              # origin 검사는 https 만


def test_install_script_cannot_silently_drop_a_scheme_or_the_reinstall_guard():
    """위 테스트는 스킴 이름이 heredoc 리터럴에 박혀 있어서만 통과한다 — 리뷰
    지적대로 `SCHEMES=(http https)` 가 `(http)` 로 줄거나, `--remove` 루프가
    http 만 돌거나, `prev_for` 의 재설치 가드(지금 xdg-mime 이 우리 자신이면
    .desktop 값을 지킨다)가 빠져도 그 리터럴들은 그대로 남아 그물이 초록으로
    남는다. 그래서 배열 정의와, 설치·`--remove` 두 갈래의 루프를 **각자의
    구간에서 따로** 재고, 가드 줄을 통째로 잰다 — 한 루프가 두 단언을 같이
    만족시키지 못하게."""
    src = open(os.path.join(os.path.dirname(ASSETS), "bin", "install-console-app"),
               encoding="utf-8").read()
    assert "SCHEMES=(http https)" in src

    remove_start = src.index('if [ "$action" = remove ]; then')
    remove_end = src.index("\nfi\n", remove_start)     # 이 if 를 닫는, 들여쓰기 없는 fi
    remove_block, install_block = src[remove_start:remove_end], src[remove_end:]

    assert '        for s in "${SCHEMES[@]}"; do' in remove_block
    assert 'xdg-mime default "$prev" "x-scheme-handler/$s"' in remove_block

    assert 'for s in "${SCHEMES[@]}"; do' in install_block
    assert 'xdg-mime default console-app-open.desktop "x-scheme-handler/$s"' in install_block

    assert 'if [ "$prev" = console-app-open.desktop ] && [ -f "$HANDLER_DESKTOP" ]; then' in src


# ── 사외 길(이슈 #2294 판 F 3.9) — 요청 접두를 따르는 manifest ─────────────────────────────────────

import config  # noqa: E402

OUTSIDE = "/watchdog/c/alice"


def _manifest_of(url):
    return json.loads(ui.shell_asset(url.rsplit("/", 1)[1])[0])


def test_outside_manifest_scope_and_name():
    config.set_request_base(OUTSIDE)
    try:
        murl = ui.manifest_url()
        m = _manifest_of(murl)
        page = ui.page("x", "<p>")
    finally:
        config.set_request_base(None)
    assert m["id"] == m["scope"] == m["start_url"] == OUTSIDE + "/"
    assert m["name"] == m["short_name"] == "관제소"                    # 늘 쓰는 쪽이 본이름이다 — 켬끔 네 경우는 test_one_address
    assert all(i["src"].startswith(OUTSIDE + "/assets/") for i in m["icons"])
    assert m["shortcuts"] and all(s["url"].startswith(OUTSIDE + "/") for s in m["shortcuts"])
    assert 'rel="manifest"' in page and 'crossorigin="use-credentials"' in page
    assert f'<link rel="manifest" href="{OUTSIDE}{murl}" crossorigin="use-credentials">' in page


def test_inside_manifest_unchanged():
    """접두가 빈 사내 요청은 종전 그대로 — manifest URL 이 모듈 값이고 이름이 `BRAND`, `crossorigin` 이 없다."""
    assert not config.request_is_relay()
    assert ui.manifest_url() == ui.MANIFEST_URL and ui.shell_css_url() == ui.SHELL_CSS_URL
    m = _manifest_of(ui.manifest_url())
    assert m == ui.MANIFEST and m["name"] == ui.BRAND
    page = ui.page("x", "<p>")
    assert f'<link rel="manifest" href="{ui.MANIFEST_URL}">' in page
    assert "crossorigin" not in page


def test_outside_assets_are_cached_per_prefix():
    config.set_request_base(OUTSIDE)
    try:
        a = (ui.manifest_url(), ui.shell_css_url())
        b = (ui.manifest_url(), ui.shell_css_url())
    finally:
        config.set_request_base(None)
    assert a == b and a[0] != ui.MANIFEST_URL and a[1] != ui.SHELL_CSS_URL     # 사외 한 벌, 사내와 다른 내용주소


def test_set_voice_rebuilds_the_outside_manifest():
    """도메인으로 깐 앱의 바로가기도 음성 켬끔을 따른다 — 접두마다 캐시한 manifest 를 비운다(이슈 #20347)."""
    config.set_request_base(OUTSIDE)
    try:
        before = _manifest_of(ui.manifest_url())["shortcuts"]
        ui.set_voice(True)
        after = _manifest_of(ui.manifest_url())["shortcuts"]
    finally:
        ui.set_voice(False)
        config.set_request_base(None)
    assert OUTSIDE + "/secretary?voice=1" not in [s["url"] for s in before]
    assert after[1] == {"name": "음성 메시지 — 조수", "url": OUTSIDE + "/secretary?voice=1"}


def test_set_mine_clears_prefix_cache(monkeypatch):
    """내 메뉴를 바꾸면 사외 접두의 manifest(바로가기가 내 메뉴에서 파생)도 새 해시로 다시 지어진다."""
    for name in ("_MINE", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))          # 끝나면 되돌린다(`set_mine` 이 바꾸는 셋)
    monkeypatch.setattr(ui, "_PREFIX_ASSETS", {})
    ui.set_mine(())
    config.set_request_base(OUTSIDE)
    try:
        before = ui.manifest_url()
        ui.set_mine(("/issues", "/decisions", "/infra", "/merge", "/batch"))
        assert ui._PREFIX_ASSETS == {}
        after = ui.manifest_url()
        assert after != before
        assert [s["url"] for s in _manifest_of(after)["shortcuts"]] == [
            OUTSIDE + p for p in ("/secretary", "/issues", "/decisions", "/infra")]
    finally:
        config.set_request_base(None)
