"""code-server 워크트리 선택 창(`/o`, 이슈 #1015)과 드로어 바로가기 단축키.

지키는 것. ① 정렬은 **reflog 본문 시각**이다 — 파일 mtime 으로 바꾸면 수십 개가
같은 분으로 뭉친다(실측). ② 본체가 맨 위, detached 는 「기타」로 맨 아래.
③ 바로가기 글자는 화면 글자와 한 표처럼 겹침 검사를 받고, 팔레트(screens())에는 안 섞인다.
"""
import copy
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from helpers import LiveConsole  # noqa: E402

import codepick  # noqa: E402
import config  # noqa: E402
import hotkeys  # noqa: E402
import mirror  # noqa: E402
import plugin_registry  # noqa: E402
import ui  # noqa: E402
import wtread  # noqa: E402

# code-server 링크를 재는 파일 — 사이트 설정 없는 스위트(이슈 #1050)에서 주소를 세운다.
pytestmark = pytest.mark.usefixtures("code_server_base")

T0 = 1_780_000_000            # 고정 epoch — 픽스처에 달력 날짜를 박지 않는다


def _git(repo, *args, when=None, cwd=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    if when is not None:
        # reflog 줄의 시각은 committer ident 를 따른다 — 이 값이 정렬 근거가 된다.
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = f"@{when} +0900"
    subprocess.run(["git", *args], cwd=str(cwd or repo), env=env, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """본체(main) + 브랜치 워크트리 셋(작업 시각이 서로 다름) + detached 하나."""
    r = tmp_path / "proj"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main", when=T0)
    _git(r, "commit", "-q", "--allow-empty", "-m", "init", when=T0)
    wt = r / ".worktrees"
    for name, born, work in (("old", T0 + 100, T0 + 200),
                             ("busy", T0 + 300, T0 + 900),
                             ("fresh", T0 + 800, None)):
        _git(r, "worktree", "add", "-q", "-b", name, str(wt / name), when=born)
        if work:
            _git(r, "commit", "-q", "--allow-empty", "-m", "w", when=work, cwd=wt / name)
    _git(r, "worktree", "add", "-q", "--detach", str(wt / "gate"), when=T0 + 1000)
    return r


def test_rows_order_main_then_branches_by_reflog_then_detached(repo):
    rows = codepick.repo_rows(str(repo))
    assert [(x["slug"], x["kind"]) for x in rows] == [
        ("proj", "main"),
        ("busy", "branch"),      # 마지막 작업 T0+900 — 만든 때(T0+300)보다 늦은 쪽
        ("fresh", "branch"),     # 만든 때 T0+800, 작업 없음
        ("old", "branch"),
        ("gate", "other"),       # 가장 최근(T0+1000)이지만 detached 라 맨 아래
    ]
    assert rows[1]["ts"] == T0 + 900 and rows[1]["branch"] == "busy"


def test_order_ignores_file_mtime(repo):
    """reflog 파일의 mtime 을 뒤집어도 순서가 안 바뀐다 — 그 값은 복사·일괄 작업에 흔들린다."""
    gd = repo / ".git" / "worktrees"
    os.utime(gd / "old" / "logs" / "HEAD", (T0 + 99999, T0 + 99999))
    assert [x["slug"] for x in codepick.repo_rows(str(repo))][1:4] == ["busy", "fresh", "old"]


def test_missing_reflog_goes_to_end_of_its_group(repo):
    os.remove(repo / ".git" / "worktrees" / "busy" / "logs" / "HEAD")
    rows = codepick.repo_rows(str(repo))
    branch = [x["slug"] for x in rows if x["kind"] == "branch"]
    assert branch[-1] == "busy" and rows[[x["slug"] for x in rows].index("busy")]["ts"] == 0


def test_reflog_span_reads_head_and_tail_of_long_log(tmp_path):
    """본체 reflog 는 몇 MB 일 수 있다 — 머리·꼬리만 읽어도 첫·끝 시각이 맞아야 한다."""
    logs = tmp_path / "logs"
    logs.mkdir()
    line = "0" * 40 + " " + "1" * 40 + " t <t@t> {} +0900\tcommit: " + "m" * 80 + "\n"
    with open(logs / "HEAD", "w") as f:
        for i in range(2000):
            f.write(line.format(T0 + i))
    assert codepick._reflog_span(str(tmp_path)) == (T0, T0 + 1999)
    assert codepick._reflog_span(str(tmp_path / "nope")) == (0, 0)
    assert codepick._reflog_span(None) == (0, 0)


def test_stale_worktree_is_not_offered(repo):
    import shutil
    shutil.rmtree(repo / ".worktrees" / "old")
    assert "old" not in [x["slug"] for x in codepick.repo_rows(str(repo))]


def test_render_tabs_numbers_and_urls(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://h:8443")
    other = tmp_path / "second"
    other.mkdir()
    _git(other, "init", "-q", "-b", "main", when=T0)
    _git(other, "commit", "-q", "--allow-empty", "-m", "i", when=T0)
    html = codepick.render([str(repo), str(other), str(tmp_path / "missing")])
    assert html.count('class="pktab"') == 2                    # 없는 저장소는 탭이 안 선다
    assert ">proj<" in html and ">second<" in html
    # 결정 43(이슈 #1374) — 본체 표식은 「★」 대신 알약 「본체」. 본체가 맨 위인 계약은 그대로다.
    assert "★" not in html and '<span class="pill idle">본체</span> <span data-fi="0">proj</span>' in html
    assert html.index(">본체<") < html.index(">busy<")
    assert "기타 (detached)" in html
    assert f'href="https://h:8443/?folder={str(repo).replace("/", "%2F")}"' in html
    assert '<span class="pknum">5</span>' in html             # 다섯 줄 — 1~5 번호
    assert ui.CODEPICK_JS in html


def test_a_branch_of_another_pc_gets_no_code_server_link(repo, tmp_path, monkeypatch):
    """code-server 는 이 PC 의 폴더만 연다. 다른 PC 의 워크트리는 관제소의 저장소에 브랜치가 와 있고 목록에 있어도, 같은 이름의 폴더가 이 PC 에
    있어도 줄이 안 는다."""
    monkeypatch.setattr(config, "MERGE_REPOS", {"proj": {"path": str(repo), "base": "main", "label": "proj"}})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo),))
    alone = codepick.render([str(repo)])
    _git(repo, "update-ref", "refs/pc/w1/heads/faraway", "main")
    _git(repo, "update-ref", "refs/heads/faraway", "main")
    here = tmp_path / "faraway"
    here.mkdir()
    rows = [{"path": str(p), "branch": b, "head": "", "main": m, "ts": 1}
            for p, b, m in ((repo, "main", True), (here, "faraway", False), (repo / ".worktrees" / "busy", "faraway2", False))]
    d = tmp_path / "mirror" / "w1"
    d.mkdir(parents=True)
    (d / "trees.json").write_text(json.dumps({"at": 1, "repos": {"proj": {"tips": "x", "trees": rows}}}))
    monkeypatch.setenv(mirror.ROOT_ENV, str(tmp_path / "mirror"))
    assert {"w1:faraway", "w1:busy"} <= set(wtread.far_trees().trees)
    html = codepick.render([str(repo)])
    assert html == alone and "faraway" not in html and "w1:" not in html


def test_render_numbers_only_first_nine(tmp_path, monkeypatch):
    r = tmp_path / "many"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main", when=T0)
    _git(r, "commit", "-q", "--allow-empty", "-m", "i", when=T0)
    for i in range(11):
        _git(r, "worktree", "add", "-q", "-b", f"w{i:02d}", str(r / ".worktrees" / f"w{i:02d}"),
             when=T0 + i)
    html = codepick.render([str(r)])
    assert '<span class="pknum">9</span>' in html
    assert '<span class="pknum">10</span>' not in html
    assert html.count('<span class="pknum"></span>') == 3       # 12줄 중 번호 없는 셋


def test_branch_line_hidden_when_it_only_repeats_the_name(tmp_path):
    r = tmp_path / "p"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main", when=T0)
    _git(r, "commit", "-q", "--allow-empty", "-m", "i", when=T0)
    for slug, branch in (("a1", "worktree-a1"), ("b2", "b2"), ("c3", "feature-x")):
        _git(r, "worktree", "add", "-q", "-b", branch, str(r / ".worktrees" / slug), when=T0 + 1)
    html = codepick.render([str(r)])
    assert ">worktree-a1<" not in html and ">feature-x<" in html and ">main<" in html


def test_render_with_no_repo_says_so(tmp_path):
    assert "열 워크트리가 없다" in codepick.render([str(tmp_path / "none")])


def test_tab_label_uses_merge_repo_label(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MERGE_REPOS",
                        {"k": {"path": str(tmp_path), "label": "claude-home"}})
    assert codepick._label(str(tmp_path)) == "claude-home"
    assert codepick._label(str(tmp_path / "x")) == "x"


def test_route_o_serves_picker(repo, monkeypatch):
    import console  # noqa: F401
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo),))
    with LiveConsole() as c:
        for path in ("/o", "/o/"):
            code, html = c.get(path)
            assert code == 200 and '<span class="pill idle">본체</span> <span data-fi="0">proj</span>' in html, path
        code, _html = c.get("/o/no-such-wt")             # 이름을 주면 종전 그대로
        assert code == 404


# ---- 드로어 바로가기 단축키 ------------------------------------------------------

@pytest.fixture
def boot_cache(monkeypatch, site_code_link):
    """부팅 상태(화면 + 바로가기 공장값, 켬)를 직접 세운다 — 앞 테스트가 남긴 캐시에 기대면
    파일 실행 순서가 결과를 정한다(리뷰 Important 2)."""
    monkeypatch.setattr(ui, "_HK", {"map": hotkeys.factory(), "on": True})


def test_import_time_cache_already_holds_ext_letters(tmp_path):
    """warm() 이 DB 를 읽기 전에도 바로가기 배지가 서야 한다 — `_HK` 는 바로가기 표보다
    위에서 지어지므로 ui.py 가 표 뒤에서 한 번 더 합친다."""
    # 새 프로세스에서 잰다 — 이 프로세스의 ui 는 플러그인 등록·앞 테스트가 이미 만졌고,
    # reload 하면 플러그인이 넣은 메뉴 항목이 날아가 뒤 테스트를 더럽힌다. import 때 서는
    # 바로가기는 site.toml `[[links]]` 줄이다(이슈 #1051).
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    site = tmp_path / "site.toml"
    site.write_text('[[links]]\nid = "code"\nlabel = "code-server"\nurl = "/o"\nhotkey = "k"\n',
                    encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "-c", "import json, ui; print(json.dumps(ui.hotkeys()))"],
        cwd=here, capture_output=True, text=True, check=True,
        env={**os.environ, "WATCHDOG_SITE": str(site)}).stdout
    import json
    got = json.loads(out.strip().splitlines()[-1])
    assert got["ext:code"] == "k"


def test_code_server_is_a_drawer_shortcut_to_the_picker(boot_cache):
    assert ("code", "code-server", "/o") in ui.EXT_LINKS
    html = ui.drawer("/")
    # 끝의 `data-ext` 는 「내 링크」 카드가 바로가기 절만 갈아 끼우는 표지다(이슈 #20434).
    assert 'href="/o" target="_blank" rel="noopener" data-hk="k" data-ext>code-server<' in html


def test_drawer_ext_links_carry_data_hk(boot_cache):
    html = ui.drawer("/")
    for lid, _label, url in ui.EXT_LINKS:
        ch = ui.EXT_HOTKEY_DEFAULTS.get(ui.ext_key(lid), "")
        hk = f' data-hk="{ch}"' if ch else ""       # 글자 없이 등록한 바로가기는 링크만 선다
        assert f'href="{url}" target="_blank" rel="noopener"{hk} data-ext>' in html


def test_ext_letters_are_unique_against_screens():
    """공장값끼리 이미 겹치면 /keys 저장이 영영 안 된다."""
    assert hotkeys.validate(hotkeys.factory()) == []


def test_screen_taking_an_ext_letter_is_rejected(site_code_link):
    m = hotkeys.factory()
    m["/issues"] = ui.EXT_HOTKEY_DEFAULTS["ext:code"]
    errs = dict(hotkeys.validate(m))
    assert "code-server" in errs["/issues"] and "ext:code" in errs


def test_palette_population_stays_screens_only(site_code_link):
    """팔레트는 같은 탭으로 연다 — 바로가기가 섞이면 관제소 탭이 바뀐다. 바로가기가 하나는 있어야
    재는 것이 있다 — 사이트 `[[links]]` 줄을 세운다(관제소 레인엔 플러그인 바로가기가 없다)."""
    assert ui.EXT_LINKS
    assert not any(p.startswith("ext:") for p, _l, _g in hotkeys.screens())
    assert [p for p, _l, _g in hotkeys.slots()][-len(ui.EXT_LINKS):] == [
        ui.ext_key(lid) for lid, _l, _u in ui.EXT_LINKS]


def test_form_name_for_ext_slot():
    assert hotkeys.form_name("ext:code") == "hkext_code"


def test_plugin_menu_cannot_take_an_ext_letter(monkeypatch, site_code_link):
    monkeypatch.setattr(ui, "SUBNAV", copy.deepcopy(ui.SUBNAV))
    item = plugin_registry.MenuItem("/issues", "/x1015", "엑스", "label", "/live",
                                    ui.EXT_HOTKEY_DEFAULTS["ext:code"])
    with pytest.raises(ValueError, match="단축키"):
        ui.check_menu_items([item])


def test_keys_js_opens_blank_target_in_new_tab():
    js = ui.KEYS_JS
    assert "a.target==='_blank'" in js and "window.open(a.href,'_blank','noopener')" in js


def test_codepick_js_contract():
    js = ui.CODEPICK_JS
    for needle in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "'Enter'", "' '",
                   "location.replace", "stopImmediatePropagation", "wd.codepick.tab"):
        assert needle in js, needle
    assert "addEventListener('keydown'" in js and "},true);" in js   # capture 단계


def test_codepick_js_steps_aside_for_inputs_palette_and_g_chord():
    """리뷰 Important 1 — 이 가드가 빠지면 팔레트에 `#1015` 를 치다 `1` 에서 본체가 열리고,
    j/k 로 옮긴 포커스와 Enter 가 여는 줄이 갈린다."""
    js = ui.CODEPICK_JS
    assert "input,textarea,select,[contenteditable],dialog[open]" in js
    assert "classList.contains('hk-g')" in js
    assert "addEventListener('focusin'" in js
    assert "closest('.pktab')" in js
    # 순서: 가드가 키 분기보다 먼저다
    assert js.index("dialog[open]") < js.index("k==='ArrowLeft'")
    assert js.index("hk-g") < js.index("k==='ArrowLeft'")
