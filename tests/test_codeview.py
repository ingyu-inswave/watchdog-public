"""`/code` 코드 탐색(이슈 #341) — 라우트·검증·검색 화면·조각.

지키는 것. ① repo·ref·path 가 규약 밖이면 git 도 rg 도 **안 부른다**.
② 조각(`/hits`)은 페이지 골격 없이 `#hits` 루트 하나다 — JS 가 통째로 바꿔
낀다. ③ 스냅샷 준비 중이면 `data-refetch` 로 "준비 중" 을 말한다(빈 결과로
뭉개지 않는다).
"""
import dataclasses
import datetime
import html as html_mod
import json
import os
import re
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codecache  # noqa: E402
import codeinbox  # noqa: E402
import codetrace  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import gitlog  # noqa: E402
import hotkeys  # noqa: E402
import livediff  # noqa: E402
import search  # noqa: E402
import ui  # noqa: E402
import urllib.request  # noqa: E402
import urllib.parse  # noqa: E402
from helpers import LiveConsole, css_rule, inline_assets, media_block  # noqa: E402
from test_codecache import _ENV, _g, _commit  # noqa: E402

# code-server 링크를 재는 파일 — 사이트 설정 없는 스위트(이슈 #1050)에서 주소를 세운다.
pytestmark = pytest.mark.usefixtures("code_server_base")


def _headers(base, path):
    with urllib.request.urlopen(base + path, timeout=10) as r:
        return dict(r.headers)

BAD_REVS = ["", "-rf", "--output=x", "HEAD;ls", "a..b", "a...b", "@{u}", "a b",
            "x" * 121, "../..", "HEAD:a.txt"]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    path = tmp_path / "repo"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    s1 = _commit(path, "[#341] first", **{
        "src/A.java": "class A {\n  int getName() { return 1; }\n}\n",
        "doc/r.md": "# 제목\n\n본문 a.b\n",
        "img/x.png": b"\x89PNG\r\n\x1a\n\x00",
        "data/d.json": '{"b": 1, "a": [1, 2]}',
        "data/t.csv": "h1,h2\n1,2\n3,4\n",
        "bin/blob.bin": b"\x00\x01\x02",
        "notes.txt": "plain\n"})
    _g(path, "branch", "feature/x")
    s2 = _commit(path, "second", **{"src/A.java": "class A {\n  int getName() { return 2; }\n}\n"})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return path, [s1, s2]


def _unpack(ref="main"):
    """그 ref 의 판을 미리 푼다 — 안 푼 판의 첫 화면은 아웃라인과 화면 미리보기를 빈자리로 두고 뒤에 채운다(이슈 #20668)."""
    codecache.snapshot("edge", codeview.resolve_ref("edge", ref)[1])


def _forbid_subprocess(monkeypatch):
    """git·rg 전부 금지 — 형식 검사에서 끝나야 하는 입력용."""
    def boom(*a, **k):
        raise AssertionError(f"프로세스가 실행됐다: {a[0] if a else k}")
    monkeypatch.setattr(gitlog.subprocess, "run", boom)
    monkeypatch.setattr(codecache.subprocess, "Popen", boom)
    monkeypatch.setattr(codecache.subprocess, "run", boom, raising=False)


def _forbid_engine(monkeypatch):
    """archive·rg·git show 만 금지 — ref 해석(rev-parse 1회)은 허용. 경로 검사가
    스냅샷 목록에서 끝나야 하는 입력용.

    `codeview.subprocess`·`gitlog.subprocess`·`codecache.subprocess` 는 import
    캐시 탓에 **같은 모듈 객체**다(`gitlog.subprocess is codeview.subprocess`,
    실측 확인). 게다가 stdlib `subprocess.run()` 자체가 내부에서 `Popen` 을
    부르므로(`with Popen(*popenargs, **kwargs) as process:`), `.run` 만 가려
    막아도 그 안의 `Popen` 이 그대로 막힌 채 rev-parse 의 `run()` 호출까지
    죽는다(실측) — **진짜 choke point 는 `Popen` 하나뿐**이다. 그래서 여기서
    막는 지점도 `Popen` 하나이고, 인자로 rev-parse 만 가려 통과시킨다."""
    real_popen = codecache.subprocess.Popen

    def guard_popen(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and len(cmd) > 3 and cmd[0] == "git" and cmd[3] == "rev-parse":
            return real_popen(cmd, *a, **k)
        raise AssertionError(f"엔진 프로세스가 실행됐다: {cmd}")

    monkeypatch.setattr(codecache.subprocess, "Popen", guard_popen)


def test_parse_segments_and_encoded_ref():
    assert codeview.parse("/code") == ("", "", "", "")
    assert codeview.parse("/code/edge/origin%2Fdevelop") == ("edge", "origin/develop", "", "")
    assert codeview.parse("/code/edge/main/blob/src/A%20B.java") == ("edge", "main", "blob", "src/A B.java")
    assert codeview.parse("/code/edge/main/hits") == ("edge", "main", "hits", "")
    assert codeview.parse("/code/edge/main/what/x")[2] == "what"    # handle 이 404


def test_url_roundtrips_through_parse():
    u = codeview.url("edge", "origin/develop", "blob", "src/A B.java", q="x y")
    path, _sep, query = u.partition("?")
    assert codeview.parse(path) == ("edge", "origin/develop", "blob", "src/A B.java")
    assert "q=x+y" in query


@pytest.mark.parametrize("rev", BAD_REVS)
def test_bad_ref_is_404_without_any_process(rev, repo, monkeypatch):
    _forbid_subprocess(monkeypatch)
    r = codeview.handle("/code/edge/" + rev.replace("/", "%2F"), {})
    assert r.code == 404 and "허용되지 않는 ref" in r.body


def test_unknown_repo_and_action_are_404_without_process(repo, monkeypatch):
    _forbid_subprocess(monkeypatch)
    assert codeview.handle("/code/nope/main", {}).code == 404
    assert codeview.handle("/code/edge/main/what/x", {}).code == 404


def test_unresolvable_ref_is_404(repo):
    r = codeview.handle("/code/edge/nope-branch", {})
    assert r.code == 404 and "해석 안 됨" in r.body


def test_landing_lists_repos_and_redirects_form(repo):
    r = codeview.handle("/code", {})
    assert r.code == 200 and "EdgeSquare" in r.body and 'name="ref"' in r.body
    r = codeview.handle("/code", {"repo": ["edge"], "ref": ["feature/x"]})
    assert r.code == 302
    assert dict(r.headers)["Location"] == "/code/edge/feature%2Fx/changes"     # 변경 파일부터(이슈 #695 M)
    assert codeview.handle("/code", {"repo": ["nope"], "ref": ["main"]}).code == 404


def test_landing_lists_recent_snapshot_shas(repo, monkeypatch):
    """리뷰 룰링(4c) — 스냅샷을 한 번 뜨면 `/code` 랜딩이 그 sha 를 보여준다."""
    _path, shas = repo
    s2 = shas[1]
    codeview.get_snap("edge", s2)
    r = codeview.handle("/code", {})
    assert r.code == 200 and s2[:10] in r.body


def test_search_page_has_input_hits_root_and_js_hook(repo):
    r = codeview.handle("/code/edge/main", {"q": ["getName"]})
    assert r.code == 200
    assert 'id="codeq"' in r.body and 'id="hits"' in r.body
    assert 'data-hits="/code/edge/main/hits"' in r.body
    assert "<mark>getName</mark>" in r.body            # 서버 렌더 — JS 없이도 결과
    assert "src/A.java" in r.body
    # 히트 링크는 `q=` 를 실어 보낸다 — 뷰어가 검색어를 이어받는 유일한 입구다(#390).
    assert "/code/edge/main/blob/src/A.java?q=getName#L2" in r.body


def test_hits_fragment_is_bare_root(repo):
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"]})
    assert r.code == 200 and r.body.startswith('<div id="hits"') and "<!doctype" not in r.body
    assert "ms" in r.body                                # 자기 실측
    r = codeview.handle("/code/edge/main/hits", {"q": [""]})
    assert r.body.startswith('<div id="hits"') and "mark" not in r.body


def test_hits_path_section_and_slash_opens_it(repo):
    r = codeview.handle("/code/edge/main/hits", {"q": ["src/A"]})
    assert "경로 일치" in r.body and 'id="ph-main" checked' in r.body   # `/` 든 질의 → 펼침
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"]})
    assert "경로 일치" not in r.body                              # 경로에 없는 낱말 → 절 없음


def test_hits_pending_snapshot_says_so_with_refetch(repo, monkeypatch):
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=0))
    r = codeview.handle("/code/edge/main/hits", {"q": ["x"]})
    assert "준비 중" in r.body and 'data-refetch="/code/edge/main/hits?q=x"' in r.body


def test_pending_refetch_keeps_the_knobs(repo, monkeypatch):
    """준비 중에 걸린 첫 조회만 손잡이를 잃으면 안 된다 — 재조회 URL 이 `c`·`w`·`off`
    를 그대로 들고 간다. 기본 상태의 URL 은 `url()` 이 빈 값을 떨어내 예전과 같다."""
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=0))
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["x"], "c": ["i"], "w": ["1"], "off": ["300"]})
    m = re.search(r'data-refetch="([^"]+)"', r.body)
    assert m, r.body[:200]
    assert "c=i" in m.group(1) and "w=1" in m.group(1) and "off=300" in m.group(1)


def test_pagenav_has_a_style_rule(repo):
    """스타일 없는 `<p>` 안에 버튼 둘이 붙어 서면 폰에서 눌러 나눌 수 없다."""
    assert "gap" in css_rule(ui.CSS, ".pagenav")


def test_hits_multi_ref_sections(repo):
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "refs": ["feature/x"]})
    assert r.body.count("return 1") == 1 and r.body.count("return 2") == 1
    assert "/code/edge/feature%2Fx/blob/src/A.java" in r.body
    r = codeview.handle("/code/edge/main/hits", {"q": ["x"], "refs": [",".join(["main"] * 9)]})
    assert "8개" in r.body                                # 상한 실토


def test_hits_regex_error_is_a_fragment_not_500(repo):
    r = codeview.handle("/code/edge/main/hits", {"q": ["("], "mode": ["re"]})
    assert r.code == 200 and "정규식 오류" in r.body


def test_hits_regex_mode_marks_via_spans(repo):
    """정규식 모드에도 `<mark>` 가 있고, 옛 안내문은 사라진다(위생 15·16) —
    마크는 rg `--json` 의 submatches 로 내므로 파이썬 `re` 재실행이 없다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["a.b"], "mode": ["re"]})
    assert r.code == 200
    assert "<mark>a.b</mark>" in r.body
    assert "정규식 모드는 일치 자리를 표시하지 않는다" not in r.body
    r = codeview.handle("/code/edge/main/hits", {"q": ["("], "mode": ["re"]})
    assert "정규식 모드는 일치 자리를 표시하지 않는다" not in r.body     # 오류 때도


def test_hits_snapshot_failure_isolates_the_broken_ref(repo, monkeypatch):
    """리뷰 Important — 여러 ref 중 하나의 스냅샷이 깨져도(git archive/tar 결함)
    나머지 건강한 ref 의 결과는 살아야 한다."""
    _path, shas = repo
    s1, _s2 = shas                              # feature/x 는 첫 커밋(s1) 을 가리킨다
    real_get_snap = codeview.get_snap

    def flaky(repo_key, sha):
        if sha == s1:
            raise gitlog.GitError("boom")
        return real_get_snap(repo_key, sha)

    monkeypatch.setattr(codeview, "get_snap", flaky)
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "refs": ["feature/x"]})
    assert r.code == 200 and r.body.startswith('<div id="hits"')
    assert "스냅샷 실패" in r.body
    assert "return 2" in r.body                  # main(건강한 ref) 결과는 살아 있다


def test_hits_unresolvable_extra_ref_notes_but_main_still_renders(repo):
    """리뷰(4d) — refs 에 못 푸는 이름이 섞여도 note 로만 알리고 본 ref 결과는
    그대로 낸다(기존 `test_unresolvable_ref_is_404` 는 주 ref 가 대상이라
    별개 경로다)."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "refs": ["nope-branch"]})
    assert r.code == 200
    assert "해석 안 됨" in r.body
    assert "return 2" in r.body


def test_repos_param_parses_pairs():
    assert codeview._repos_param({"repos": ["edge:develop,claude:main"]}) == [
        ("edge", "develop"), ("claude", "main")]


def test_repos_param_drops_unknown_repo():
    """이 조각은 400 을 안 낸다 — 등록 밖 저장소 키는 조용히 버린다."""
    assert codeview._repos_param({"repos": ["nope:x,claude:main"]}) == [("claude", "main")]
    assert codeview._repos_param({}) == []


def test_repos_param_caps():
    raw = ",".join(f"claude:r{i}" for i in range(9))
    assert len(codeview._repos_param({"repos": [raw]})) == codeview.REPOS_MAX


def test_cross_repo_failure_isolated(repo, monkeypatch):
    """한 저장소의 스냅샷 실패가 다른 저장소 절을 안 죽인다 — ref 격리와 같은 계약."""
    path, _shas = repo
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(path))
    real = codeview.get_snap

    def _boom(key, sha):
        if key == "claude":
            raise gitlog.GitError("일부러 실패")
        return real(key, sha)

    monkeypatch.setattr(codeview, "get_snap", _boom)
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["getName"], "repos": ["claude:main"]})
    assert r.code == 200 and r.body.startswith('<div id="hits"')
    assert "일부러 실패" in r.body
    assert 'class="card hits"' in r.body          # edge 절은 살아 있다
    assert "return 2" in r.body


def test_cross_repo_sections_carry_the_repo_label(repo, monkeypatch):
    """저장소가 섞이면 절 머리는 `<라벨> · <ref>` 다 — ref 만 내면 두 저장소의
    같은 이름 브랜치를 화면에서 못 가른다."""
    path, _shas = repo
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(path))
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["getName"], "repos": ["claude:main"]})
    assert r.code == 200
    assert "<b>EdgeSquare · main</b>" in r.body
    assert "<b>claude-home · main</b>" in r.body
    ids = re.findall(r'<input type="checkbox" class="tgl" id="([^"]+)"', r.body)
    assert len(ids) >= 2 and len(ids) == len(set(ids)), ids          # 접이 id 가 겹치면 둘째 절 머리가 첫 절을 여닫는다(이슈 #20681)


def test_cross_repo_refetch_url_keeps_repos(repo, monkeypatch):
    """준비 중이라 다시 오는 URL 이 횡단 손잡이를 잃으면 재조회가 저장소 하나로
    되돌아간다(대소문자·장 손잡이와 같은 계약)."""
    path, _shas = repo
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(path))
    monkeypatch.setattr(codeview, "get_snap",
                        lambda key, sha: codecache.Pending(since=0.0))
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["getName"], "repos": ["claude:main"]})
    m = re.search(r'data-refetch="([^"]+)"', r.body)
    assert m, r.body[:200]
    assert "repos=claude%3Amain" in m.group(1)


def test_search_form_offers_the_other_repo(repo, monkeypatch):
    """횡단 칸은 `claude:main` 을 박지 않는다 — 등록 목록에서 *상대* 저장소와
    그 저장소의 base 를 끌어와야 claude-home 쪽에서 연 화면도 맞는다."""
    path, _shas = repo
    r = codeview.handle("/code/edge/main", {"q": ["getName"]})
    tag = r.body[r.body.index('id="codeall"'):]
    tag = tag[:tag.index(">") + 1]
    assert 'name="repos" value="claude:main"' in tag and "checked" not in tag
    assert "claude-home" in r.body
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(path))
    r2 = codeview.handle("/code/claude/main", {"q": ["getName"], "repos": ["edge:develop"]})
    tag2 = r2.body[r2.body.index('id="codeall"'):]
    tag2 = tag2[:tag2.index(">") + 1]
    assert 'name="repos" value="edge:develop"' in tag2 and "checked" in tag2


def test_code_js_carries_the_cross_repo_box():
    """조각 URL 에 안 실리면 글자마다 도는 검색이 저장소 하나로 되돌아간다."""
    src = ui.CODE_JS
    assert "getElementById('codeall')" in src and "p.set('repos'," in src
    assert src.count("addEventListener('change',go)") >= 6


def test_handle_hits_exception_becomes_fragment_not_500(repo, monkeypatch):
    """리뷰 Important — `render_hits` 밖으로 새는 어떤 예외도 `handle()` 을 뚫고
    나가면 안 된다. hits 조각 요청이면 조각(#hits) 으로 접는다 — 전체 문서를
    내면 AJAX 쪽 `template.innerHTML` 이 그걸 삼키고 조용히 빈 스왑이 된다."""
    def boom(*_a, **_k):
        raise RuntimeError("x")

    monkeypatch.setattr(codeview, "render_hits", boom)
    r = codeview.handle("/code/edge/main/hits", {"q": ["a"]})
    assert r.code == 200 and r.body.startswith('<div id="hits"') and "검색 실패" in r.body


def test_handle_search_exception_becomes_full_page(repo, monkeypatch):
    """같은 룰링 — hits 가 아닌 경로는 전체 페이지로 접는다."""
    def boom(*_a, **_k):
        raise RuntimeError("y")

    monkeypatch.setattr(codeview, "render_search", boom)
    r = codeview.handle("/code/edge/main", {})
    assert r.code == 200 and "조회 실패" in r.body


def test_code_js_contract():
    assert "150" in ui.CODE_JS and "seq" in ui.CODE_JS
    assert "replaceState" in ui.CODE_JS and "data-refetch" in ui.CODE_JS
    assert "codeq" in ui.CODE_JS and "hits" in ui.CODE_JS
    assert ui.CODE_JS in inline_assets(ui.page("x", ""))
    # 컨트롤러 룰링 2 — 초기 로드에도 폴링해야 한다: 페이지가 스냅샷 준비 중인
    # 채로 처음 열려도(`#hits` 에 `data-refetch` 가 이미 실려 온다) JS 가
    # 재조회를 건다. swap 이후 경로와 별개로 초기화 경로가 있어야 하므로
    # `getAttribute('data-refetch')` 가 최소 두 번(초기+swap 뒤) 나와야 한다.
    assert ui.CODE_JS.count("getAttribute('data-refetch')") >= 2


def test_code_js_polls_on_initial_load_too():
    """룰링 2 전용 — swap() 호출 전, IIFE 초기화 구간에서 이미 `#hits` 의
    `data-refetch` 속성을 읽어 2000ms 뒤 재조회를 예약해야 한다(15회 상한
    동일)."""
    src = ui.CODE_JS
    swap_idx = src.index("function swap")
    init_calls = src[:swap_idx].count("getAttribute('data-refetch')")
    assert init_calls >= 1, "초기화 구간(swap 정의 이전)에 data-refetch 초기 폴링이 없다"
    assert "2000" in src


def test_console_routes_code():
    import console
    # 핸들러 메서드를 직접 부르지 않고 분기 문자열과 handle 호출 형태를 잰다 —
    # 응답 종류(302·바이트·HTML) 분기는 라이브 스모크(spec §6)가 잰다.
    with open(os.path.join(os.path.dirname(console.__file__), "console.py"), encoding="utf-8") as f:
        src = f.read()
    assert 'u.path == "/code" or u.path.startswith("/code/")' in src
    assert "codeview.handle(u.path, q, token=auth.page_token())" in src


BAD_PATHS = ["../x", "/etc/passwd", "src/../../x", "a\0b", "nope.java", "src"]


@pytest.mark.parametrize("p", BAD_PATHS)
def test_bad_or_missing_path_is_404_after_snapshot(repo, p, monkeypatch):
    # 스냅샷은 만들어져 있고(첫 호출), 경로 검사 뒤에는 git·rg 호출이 없어야 한다
    path, (s1, s2) = repo
    codeview.get_snap("edge", s2)
    _forbid_engine(monkeypatch)
    r = codeview.handle("/code/edge/main/blob/" + p.replace("\0", "%00"), {})
    assert r.code == 404


def test_blob_code_has_tokens_and_line_anchors(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert r.code == 200 and 'id="L2"' in r.body and 'class="l" id="L3"' in r.body
    assert '<span class="kd">class</span>' in r.body or '<span class="k' in r.body
    assert "src/A.java" in r.body and '<style>' in r.body and ".hl ." in r.body


def test_blob_line_anchors_match_source_with_leading_blank_lines(repo):
    path, _ = repo
    _commit(path, "blank", **{"src/Blank.java": "\n\nint a;\n\n"})
    r = codeview.handle("/code/edge/main/blob/src/Blank.java", {})
    assert r.body.count('class="l" id="L') == 4                # stripnl=False 아니면 1
    assert 'id="L3"><span class="ln">3</span>' in r.body and "int" in r.body.split('id="L3"')[1][:200]
    # 앵커 정합만으론 부족하다 — `stripnl=False` 제거는 길이 가드가 흡수해
    # 앵커를 안 깨므로(mutations.md ④), 하이라이트 소실 자체를 그물로 잡는다.
    _lines, mode = codeview.code_lines("Blank.java", "\n\nint a;\n\n")
    assert mode == "hl"


def test_blob_md_renders_and_has_raw_fold(repo):
    r = codeview.handle("/code/edge/main/blob/doc/r.md", {})
    assert re.search(r'<h3 id="[^"]+"><span class="mdln" id="L1"></span>제목</h3>', r.body)
    assert "원문" in r.body and 'id="L1"' in r.body


def test_blob_md_render_resolves_relative_links_against_its_dir(repo):
    """코드 화면 md 렌더의 상대 링크(이슈 #20402) — 그 md 의 디렉터리 기준으로 풀어 같은 저장소·같은 판의 blob·tree 로
    간다. 저장소 밖·없는 경로는 글자로 남는다(죽은 링크 없음). 닻 `#…` 은 `.md` blob 만 붙여 낸다(이슈 #20571 — 그 화면이 머리글 id 를
    가진다) — 코드 파일의 `#L2` 는 버린다. 같은 문서 `[닻](#x)` 는 이제 링크다(머리글 id 를 단다)."""
    path, _ = repo
    _commit(path, "links", **{"doc/g/g.md": (
        "[`r.md`](../r.md) [A](../../src/A.java#L2) [데이터](../../data/) [루트](../..)\n"
        "[없음](nope.md) [밖](../../../etc/passwd) [닻](#x) [웹](https://example.com) [절](../r.md#제목-1)\n\n"
        "| 파일 | 설명 |\n|---|---|\n| [`notes`](../../notes.txt) | 표 칸 |\n")})
    body = codeview.handle("/code/edge/main/blob/doc/g/g.md", {}).body
    mdcard = body[body.index('class="card mdread"'):body.index('id="mdraw"')]
    # 다른 파일로 가는 blob 링크는 보던 파일을 탭으로 싣는다(`url` 의 기존 규약 — 「이전 파일은 탭에 남는다」)
    assert 'href="/code/edge/main/blob/doc/r.md?t=doc%2Fg%2Fg.md"' in mdcard
    assert 'href="/code/edge/main/blob/doc/r.md?t=doc%2Fg%2Fg.md#제목-1">절</a>' in mdcard   # `.md` blob 은 `#닻` 이 산다
    mdcard = re.sub(r'\?t=[^"]*', "", mdcard)
    assert '<a href="/code/edge/main/blob/doc/r.md"><code>r.md</code></a>' in mdcard
    assert '<a href="/code/edge/main/blob/src/A.java">A</a>' in mdcard
    assert '<a href="/code/edge/main/tree/data">데이터</a>' in mdcard
    assert '<a href="/code/edge/main/tree">루트</a>' in mdcard
    assert '<a href="/code/edge/main/blob/notes.txt"><code>notes</code></a>' in mdcard
    for left in ("[없음](nope.md)", "[밖](../../../etc/passwd)"):
        assert left in mdcard, left
    assert '<a href="#x">닻</a>' in mdcard
    assert 'href="https://example.com"' in mdcard


def test_blob_md_render_carries_heading_ids_and_line_anchors_once(repo):
    """렌더 화면이 머리글 id 와 줄 닻 `id="L<n>"` 을 갖는다(이슈 #20571) — `…/blob/<md>#L128` 이 렌더 블록에 닿는다. 줄 닻은
    렌더 카드 안에만 하나씩이고 접힌 원문 줄은 id 를 떼 같은 id 가 둘이 아니다."""
    path, _ = repo
    _commit(path, "lnanchor", **{"doc/l.md": "# 제목\n\n본문 첫\n본문 둘\n\n## 같은\n\n## 같은\n\n```py\nx\n```\n"})
    body = codeview.handle("/code/edge/main/blob/doc/l.md", {}).body
    card = body[body.index('class="card mdread"'):body.index('id="mdraw"')]
    raw = body[body.index('id="mdraw"'):]
    assert re.findall(r'<h(\d) id="([^"]+)"', card) == [("3", "제목"), ("4", "같은"), ("4", "같은-1")]
    ids = [int(n) for n in re.findall(r'class="mdln" id="L(\d+)"', card)]
    assert ids == list(range(1, 14))                                  # 1..N 이 한 번씩(꼬리 빈 줄까지)
    assert '<p><span class="mdln" id="L2"></span><span class="mdln" id="L3"></span><span class="mdln" id="L4"></span>본문 첫<br>본문 둘</p>' in card
    # 접이 줄은 id 대신 data-n — 코멘트 바구니(web/tray.js trayNo·trayText)가 그 번호로 줄을 담는다
    assert 'id="L3"' not in raw and re.findall(r'<div class="l" data-n="(\d+)">', raw)[:3] == ["1", "2", "3"]
    js = open(os.path.join(os.path.dirname(codeview.__file__), "web/tray.js"), encoding="utf-8").read()
    assert "dataset.n" in js and '.code > .l[data-n="' in js
    assert len(re.findall(r'id="L3"', body)) == 1                    # 화면 전체에서도 하나
    assert re.search(r'<pre>.*?</pre>', card) and '<span class="mdln" id="L10"></span><span class="mdln" id="L11"></span>' \
        '<span class="mdln" id="L12"></span><pre>' in card


def test_blob_md_source_mode_keeps_code_line_ids_and_rendered_fold_has_none(repo):
    """원문 모드(`v=src`)는 코드 줄이 `#L` 을 받고, 접힌 렌더엔 줄 닻이 없다(같은 id 가 둘이 되지 않는다). 머리글 id 는 있다."""
    path, _ = repo
    _commit(path, "lnsrc", **{"doc/m.md": "# 제목\n\n본문\n"})
    body = codeview.handle("/code/edge/main/blob/doc/m.md", {"v": ["src"]}).body
    assert 'class="l" id="L3"' in body and "mdln" not in body
    assert '<h3 id="제목">제목</h3>' in body


def test_blob_md_render_link_hook_off_in_source_mode_fold_too(repo):
    """원문 모드(`v=src`)의 접힌 렌더도 같은 링크를 건다 — 두 자리가 한 렌더를 쓴다."""
    path, _ = repo
    _commit(path, "links2", **{"doc/h.md": "[r](r.md)\n"})
    body = codeview.handle("/code/edge/main/blob/doc/h.md", {"v": ["src"]}).body
    assert '<a href="/code/edge/main/blob/doc/r.md?t=doc%2Fh.md">r</a>' in body


def test_blob_image_uses_raw_even_though_excluded_from_snapshot(repo):
    r = codeview.handle("/code/edge/main/blob/img/x.png", {})
    assert r.code == 200 and 'src="/code/edge/main/raw/img/x.png"' in r.body
    raw = codeview.handle("/code/edge/main/raw/img/x.png", {})
    assert raw.code == 200 and raw.ctype == "image/png" and raw.body.startswith(b"\x89PNG")


def test_raw_binary_is_attachment_and_svg_gets_csp(repo):
    path, _ = repo
    _commit(path, "svg", **{"img/v.svg": "<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>"})
    raw = codeview.handle("/code/edge/main/raw/bin/blob.bin", {})
    assert raw.ctype == "application/octet-stream"
    assert any(k == "Content-Disposition" and "attachment" in v for k, v in raw.headers)
    svg = codeview.handle("/code/edge/main/raw/img/v.svg", {})
    assert svg.ctype == "image/svg+xml"
    assert any(k == "Content-Security-Policy" and "default-src 'none'" in v for k, v in svg.headers)


def test_viewer_kind_treats_html_as_renderable_but_not_xml():
    assert codeview.viewer_kind("a/b.html", b"<h1>") == "html"
    assert codeview.viewer_kind("a/b.HTM", b"<h1>") == "html"
    # xml 은 판 밖이다(WebSquare 화면 XML 을 브라우저 트리로 띄워 봐야 값이 없다).
    assert codeview.viewer_kind("a/b.xml", b"<a/>") == "code"


def test_blob_html_renders_in_sandboxed_iframe_and_keeps_the_source(repo):
    path, _ = repo
    _commit(path, "html", **{"site/p.html": "<html><body><h1>안녕</h1></body></html>"})
    r = codeview.handle("/code/edge/main/blob/site/p.html", {})
    assert r.code == 200
    # 코드가 기본이고 미리보기는 접혀 있다(#717 눈 게이트 A=1) — 접이는 페이지에
    # **미리보기 하나뿐**이라 원문 `id="L1"` 은 접이 밖에 선다.
    assert '<iframe class="htmlprev" src="/code/edge/main/preview/site/p.html"' in r.body
    assert 'sandbox="allow-scripts"' in r.body
    assert 'id="htmlprev"' in r.body and 'id="htmlprev" checked' not in r.body
    assert "미리보기" in r.body and 'id="L1"' in r.body
    assert 'id="htmlraw"' not in r.body and r.body.count('class="tgl"') == 1
    # 높이 규칙이 없으면 iframe 은 브라우저 기본값 150px 로 접힌다 — 문자열로 잰다.
    assert ".htmlprev{" in ui.CSS and "height:" in ui.CSS.split(".htmlprev{")[1].split("}")[0]


def test_preview_serves_html_for_the_browser_while_raw_still_downloads(repo):
    path, _ = repo
    _commit(path, "html2", **{"site/q.html": "<h1>hi</h1>"})
    r = codeview.handle("/code/edge/main/preview/site/q.html", {})
    assert r.code == 200 and r.ctype == "text/html; charset=utf-8"
    # 격리 문서의 저장소 대역이 앞에 붙는다(이슈 #20827) — 문서 자체와 다른 형식은 그대로다
    import showroute
    assert r.body == showroute.STORE_TAG + b"<h1>hi</h1>"
    assert not any(k == "Content-Disposition" for k, _v in r.headers)
    # raw 는 그대로 내려받기다 — 두 라우트가 갈린 채여야 한다(#368 은 raw 를 바꾸지 않는다).
    raw = codeview.handle("/code/edge/main/raw/site/q.html", {})
    assert raw.ctype == "application/octet-stream"
    assert any(k == "Content-Disposition" and "attachment" in v for k, v in raw.headers)


def test_preview_csp_sandboxes_without_same_origin_or_popups(repo):
    path, _ = repo
    _commit(path, "html3", **{"site/r.html": "<h1>x</h1>"})
    r = codeview.handle("/code/edge/main/preview/site/r.html", {})
    csp = [v for k, v in r.headers if k == "Content-Security-Policy"]
    assert csp and "sandbox" in csp[0] and "allow-scripts" in csp[0]
    # 이 세 낱말이 console.DOCS_CSP 주석의 사슬을 되연다(window.open → 콘솔 DOM →
    # 토큰 hidden → 상태 변경 POST). 문자열을 직접 잰다 — 변이가 조용히 통과하면
    # 그물이 없는 것과 같다.
    for danger in ("allow-same-origin", "allow-popups", "allow-top-navigation"):
        assert danger not in csp[0]
    # 나가는 쪽 — fetch·XHR·WebSocket·sendBeacon 을 닫는다(리뷰 I3). 상대 리소스는
    # `connect-src` 관할이 아니라 이 한 줄로 깨지지 않는다.
    assert "connect-src 'none'" in csp[0]
    assert any(k == "Referrer-Policy" and v == "no-referrer" for k, v in r.headers)
    # 타입과 무관하게 붙는다 — css 하나로도 확인한다(HTML 만 두르면 js 가 샌다).
    _commit(path, "css", **{"site/s.css": "h1{color:red}"})
    css = codeview.handle("/code/edge/main/preview/site/s.css", {})
    assert any(k == "Content-Security-Policy" and "sandbox" in v for k, v in css.headers)


def test_preview_serves_relative_assets_with_their_own_types(repo):
    """미리보기의 값은 문서가 부르는 옆 파일에 있다 — 같은 라우트가 그것도 낸다."""
    path, _ = repo
    _commit(path, "assets", **{"site/a/s.css": "h1{color:red}",
                               "site/a/m.js": "console.log(1)",
                               "site/a/w.woff2": b"wOF2\x00",
                               "site/a/x.weird": "?"})
    def ct(p):
        return codeview.handle("/code/edge/main/preview/site/a/" + p, {}).ctype
    assert ct("s.css") == "text/css; charset=utf-8"
    assert ct("m.js") == "text/javascript; charset=utf-8"
    assert ct("w.woff2") == "font/woff2"                 # 스냅샷 제외 확장자 = git show 갈래
    # 표 밖 확장자는 미리보기 대상이 아니다 — jar·zip·exe 를 낼 값은 0인데, raw 와
    # 달리 미리보기는 **문서가 스스로 부를 수 있어** 자동 발화 표면만 넓힌다.
    assert codeview.handle("/code/edge/main/preview/site/a/x.weird", {}).code == 404
    png = codeview.handle("/code/edge/main/preview/img/x.png", {})
    assert png.ctype == "image/png" and png.body.startswith(b"\x89PNG")


def test_blob_html_keeps_find_bar_and_line_anchor_reachable(repo):
    """검색 히트가 `blob/<path>#L<n>` 으로 들어오는 주 진입로다 — 미리보기를 얹느라
    그 길을 막으면 3,000줄짜리 문서에서 그 줄을 손으로 찾아야 한다(리뷰 I1)."""
    path, _ = repo
    _commit(path, "htmlfind", **{"site/f.html": "<p>alpha</p>\n<p>beta</p>\n<p>gamma</p>\n"})
    r = codeview.handle("/code/edge/main/blob/site/f.html", {})
    assert 'id="codef"' in r.body and 'name="f"' in r.body        # 찾기 칸이 그려진다
    assert 'class="l" id="L2"' in r.body                          # 줄 앵커가 산다
    assert "addEventListener('input'" in r.body                   # 타이핑 필터 스크립트
    # 원문은 접이 밖이다(#717 눈 게이트 A=1) — 접이 안 앵커를 여는 CSS 규칙은
    # 다른 접이(md 원문 등)를 위해 남아 있지만 html 은 더는 그 길에 기대지 않는다.
    assert ".f:has(:target)>.fc" in ui.CSS
    assert 'id="htmlraw"' not in r.body
    # `?f=` 는 서버가 거르고, 원문은 그대로 펼쳐진 채다(접이는 미리보기 하나뿐).
    r2 = codeview.handle("/code/edge/main/blob/site/f.html", {"f": ["beta"]})
    assert r2.body.count('class="l" id="L') == 1 and 'id="L2"' in r2.body
    assert "3줄 중 1줄" in r2.body
    assert 'id="htmlraw"' not in r2.body and 'id="htmlprev" checked' not in r2.body


def test_preview_refuses_files_too_big_to_be_pulled_automatically(repo, monkeypatch):
    """raw 와 달리 미리보기는 **문서가 스스로 부른다** — 상한이 없으면 `<img
    src=…/preview/big>` 여섯 개로 스레드마다 그만큼을 쥔다(이 머신엔 OOM 이력)."""
    path, _ = repo
    monkeypatch.setattr(codeview, "PREVIEW_MAX_BYTES", 64)
    _commit(path, "big", **{"site/big.html": "<p>" + "x" * 200 + "</p>"})
    r = codeview.handle("/code/edge/main/preview/site/big.html", {})
    assert r.code == 413 and b"raw" in r.body
    # 거부에도 보안 헤더는 붙는다 — 주입은 실패 응답에도 온다.
    assert any(k == "Content-Security-Policy" and "sandbox" in v for k, v in r.headers)
    _commit(path, "small", **{"site/small.html": "<p>ok</p>"})
    assert codeview.handle("/code/edge/main/preview/site/small.html", {}).code == 200
    # **스냅샷 밖 갈래(제외 확장자 = 이미지·폰트)도 같은 상한을 받는다** — 하필 그
    # 갈래가 증폭 시나리오의 `<img src=…>` 경로다. 크기는 `git cat-file -s` 로 잰다
    # (읽고 나서 재면 이미 메모리를 쓴 뒤다). 상한을 스냅샷 갈래에만 걸면 여기서 RED.
    monkeypatch.setattr(codeview, "PREVIEW_MAX_BYTES", 4)
    assert codeview.get_snap("edge", _g(path, "rev-parse", "HEAD")) is not None
    assert codeview.handle("/code/edge/main/preview/img/x.png", {}).code == 413


def test_live_preview_security_headers_pass_through_the_route(repo):
    """헤더가 `codeview` 와 `console` 두 파일에 걸쳐 있다 — `handle()` 을 직접 부르는
    테스트는 `do_GET` 의 헤더 전달을 한 줄도 안 지난다(helpers.LiveConsole docstring).
    `console.py` 의 `for k, v in r.headers` 를 지우는 변이를 여기서만 잡는다."""
    path, (_s1, s2) = repo
    _commit(path, "livehtml", **{"site/live.html": "<h1>live</h1>"})
    codeview.get_snap("edge", _g(path, "rev-parse", "HEAD"))
    with LiveConsole() as c:
        h = _headers(c.base, "/code/edge/main/preview/site/live.html")
        assert h.get("Content-Type") == "text/html; charset=utf-8"
        assert h.get("X-Content-Type-Options") == "nosniff"
        # 부분문자열이 아니라 **동등** 비교 — allow-downloads·allow-modals 처럼
        # 검사 목록에 없는 낱말이 끼어드는 변이까지 함께 잡는다.
        assert h.get("Content-Security-Policy") == codeview.PREVIEW_CSP
        assert h.get("Referrer-Policy") == "no-referrer"


def test_preview_path_guard_is_the_same_as_blob(repo, monkeypatch):
    path, (_s1, s2) = repo
    codeview.get_snap("edge", s2)
    _forbid_engine(monkeypatch)
    for bad in BAD_PATHS:
        r = codeview.handle("/code/edge/main/preview/" + bad.replace("\0", "%00"), {})
        assert r.code == 404, bad


def test_blob_json_pretty_and_csv_table(repo):
    r = codeview.handle("/code/edge/main/blob/data/d.json", {})
    assert r.body.index("&quot;a&quot;") < r.body.index("&quot;b&quot;")   # sort_keys, pygments 가 " 를 escape
    assert 'id="L2"' in r.body
    path, _ = repo
    _commit(path, "bigcsv", **{"data/big.csv": "h\n" + "".join(f"{i}\n" for i in range(400))})
    r = codeview.handle("/code/edge/main/blob/data/big.csv", {})
    assert "<table" in r.body and "200행까지" in r.body and r.body.count("<tr") == 201


def test_blob_binary_by_nul_offers_raw(repo):
    r = codeview.handle("/code/edge/main/blob/bin/blob.bin", {})
    assert "raw 내려받기" in r.body and "/code/edge/main/raw/bin/blob.bin" in r.body


def test_blob_over_hl_budget_is_plain_but_whole(repo, monkeypatch):
    monkeypatch.setattr(codeview, "CODE_HL_MAX_LINES", 2)
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    # pygments 키워드 토큰(`k`·`kd`·`kt` …)만 본다 — 상단 메뉴의 단축키 글자(`kbds`, 이슈 #20243)는 강조가 아니다
    assert r.body.count('class="l" id="L') == 3 and not re.search(r'<span class="k[a-z]?">', r.body)
    assert "문법 강조 없음" in r.body and "2,000" not in r.body     # 예산 문구는 값에서


def test_blob_over_bytes_budget_says_truncated(repo, monkeypatch):
    monkeypatch.setattr(codeview, "CODE_VIEW_MAX_BYTES", 10)
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert "잘림" in r.body and "/code/edge/main/raw/src/A.java" in r.body


def test_blob_without_pygments_confesses(repo, monkeypatch):
    import builtins
    real = builtins.__import__

    def no_pyg(name, *a, **k):
        if name.startswith("pygments"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_pyg)
    codeview.hl_css.cache_clear()
    try:
        r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    finally:
        codeview.hl_css.cache_clear()
    assert "pygments 미설치" in r.body and 'id="L3"' in r.body


def test_tree_lists_dirs_first_and_excluded_files_too(repo):
    r = codeview.handle("/code/edge/main/tree", {})
    assert r.code == 200
    assert r.body.index("bin/") < r.body.index("notes.txt")
    assert "/code/edge/main/tree/img" in r.body
    r = codeview.handle("/code/edge/main/tree/img", {})
    assert "/code/edge/main/blob/img/x.png" in r.body          # 스냅샷엔 없어도 목록엔 있다
    assert codeview.handle("/code/edge/main/tree/nope", {}).code == 404


def test_blob_head_has_action_links(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"q": ["getName"]})
    for act in ("log", "blame", "pick", "diff", "raw"):
        assert f"/code/edge/main/{act}/src/A.java" in r.body
    assert "pick/src/A.java?s=getName" in r.body                 # 검색어를 추적으로 넘긴다
    assert "/code/edge/main/tree/src" in r.body                  # 경로 세그먼트 링크


@pytest.fixture
def hist(repo):
    """src/A.java 에 커밋 3개(first·second·third) + 리네임 1개."""
    path, (s1, s2) = repo
    s3 = _commit(path, "third adds removeLocal", **{
        "src/A.java": "class A {\n  int getName() { return 2; }\n  void removeLocal() {}\n  void other() {}\n}\n"})
    _g(path, "mv", "src/A.java", "src/A2.java")
    _g(path, "commit", "-q", "-m", "rename")
    s4 = _g(path, "rev-parse", "HEAD")
    return path, [s1, s2, s3, s4]


def test_log_rows_link_to_version_and_commit_and_follow_toggle(hist, monkeypatch):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/log/src/A2.java", {})
    assert r.code == 200 and r.body.count('class="row"') == 1                 # follow 없이는 rename 1건
    assert f"/code/edge/{s4}/blob/src/A2.java" in r.body and f"/git/edge/{s4}" in r.body
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    r = codeview.handle("/code/edge/main/log/src/A2.java", {"follow": ["1"]})
    assert any("--follow" in a for a in argv)
    assert r.body.count('class="row"') == 4
    # 「옛 이름까지」 칩이 켜짐(#747 — 747.2 새 이름, 켜짐은 글자가 아니라 칩 색·aria-label). 칩 요소 자체를
    # 잡는다 — 맨 `class="chip on"` 은 모든 /code 화면의 내비 칩(`_nav_chips`)으로도 참이다(리뷰 Minor).
    assert re.search(r'<a class="chip on" [^>]*aria-label="옛 이름까지 \(켜짐\)"[^>]*>옛 이름까지</a>', r.body)
    assert "리네임 추적" not in r.body                                  # 「추적」은 코드 추적(#749)에 비웠다


def test_log_rows_link_that_commits_own_diff_and_keep_cumulative(hist):
    """목록의 첫 diff 링크는 blame 띠와 **같은 뜻**이어야 한다(a=<sha>^,b=<sha>).
    종전 「현재와 diff」(a=<sha> 뿐 → b 가 현재 ref HEAD)는 없애지 않고 둘째로 남긴다 —
    "이 시점 이후로 뭐가 달라졌나"는 실제로 있는 질문이다(spec §4.5)."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/log/src/A2.java", {"follow": ["1"]})
    own = codeview.url("edge", "main", "diff", "src/A2.java", a=f"{s3}^", b=s3)
    frag = codeview.url("edge", "main", "diff", "src/A2.java", a=f"{s3}^", b=s3, frag="1")
    cumulative = codeview.url("edge", "main", "diff", "src/A2.java", a=s3)
    assert f'href="{ui.esc(own)}"' in r.body          # ① 그 커밋이 이 파일에 한 변경
    assert f'data-diff="{ui.esc(frag)}"' in r.body    # ② 제자리 펼침용 조각 주소
    assert f'href="{ui.esc(cumulative)}"' in r.body   # ③ 누적분도 남는다
    assert r.body.count('class="cdiff"') == 4         # 행 4개 전부


def test_log_and_pick_ship_the_inplace_diff_script(hist):
    """blame 만 갖고 있던 제자리 펼침 스크립트를 목록 두 화면에도 싣는다."""
    for p, q in (("/code/edge/main/log/src/A2.java", {}),
                 ("/code/edge/main/pick/src/A2.java", {"s": ["removeLocal"]})):
        r = codeview.handle(p, q)
        assert "_blband" in r.body, p


def test_blame_script_opens_list_rows_too(hist):
    """선택자가 `.bl` 에 묶여 있으면 목록 행의 `data-diff` 는 안 먹는다.
    행(`.row`)과 코드 줄(`.l`) 둘 다 매다는지 **문자열로** 잰다 — 실행 그물은 Task 6."""
    assert "closest('[data-diff]')" in ui.BLAME_JS
    assert ".row" in ui.BLAME_JS and ".l" in ui.BLAME_JS


def test_list_diff_fragment_has_its_own_left_rule():
    """`.blame .diff-frag` 로 좁혀 둔 CSS 가 목록에는 안 닿는다 — 같은 꼴을 `.rows` 에도."""
    assert css_rule(ui.CSS, ".rows .diff-frag")


def test_log_cap_says_more(hist, monkeypatch):
    monkeypatch.setattr(codeview, "LOG_MAX", 2)
    r = codeview.handle("/code/edge/main/log/src/A2.java", {"follow": ["1"]})
    assert "2+" in r.body


def test_blame_lines_equal_file_lines_and_band_links_commit(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {})
    assert r.code == 200 and r.body.count('class="l" id="L') == 5
    want = codeview.url("edge", "main", "diff", "src/A2.java", a=f"{s3}^", b=s3)
    assert f'href="{ui.esc(want)}"' in r.body                    # removeLocal 줄의 띠 → 그 커밋의 이 파일 diff
    assert 'id="blametog"' in r.body                              # 폰 기본 접힘 토글
    # 줄 5개의 커밋은 s1·s2·s3·s3·s1(실측) — 같은 커밋 연속 줄은 첫 줄만 띠라 <a> 는 4개
    assert r.body.count('<a class="bl"') == 4


def test_parse_blame_porcelain():
    sample = ("a" * 40 + " 1 1 2\nauthor 홍길동\nauthor-time 1781445811\nauthor-tz +0900\n"
              "summary x\nfilename f\n\tline one\n"
              + "a" * 40 + " 2 2\nauthor 홍길동\nauthor-time 1781445811\nauthor-tz +0900\n"
              "filename f\n\tline two\n")
    rows = codeview.parse_blame(sample)
    assert [r[3] for r in rows] == ["line one", "line two"]
    assert rows[0][1] == "홍길동" and rows[0][2] == "2026-06-14"   # 로컬 TZ(KST) 실측 and rows[0][0] == "a" * 40


def test_blame_page_shows_one_chunk_with_prev_next_links(hist, monkeypatch):
    """#954 — 줄 수 상한(종전 5,000줄 거절) 대신 쪽마다 한 구간. 줄 id 는 파일 줄 번호 그대로,
    쪽 첫 줄은 앞 줄과 같은 커밋이어도 글자 띠다(쪽마다 따로 본다)."""
    path, (s1, s2, s3, s4) = hist
    monkeypatch.setattr(codeview, "BLAME_CHUNK_LINES", 2)
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {})
    assert r.code == 200 and "줄까지" not in r.body
    assert re.findall(r'class="l" id="L(\d+)"', r.body) == ["1", "2"]
    nxt = ui.esc(codeview.url("edge", "main", "blame", "src/A2.java", **{"from": "3"}))
    assert f'href="{nxt}">다음 2줄 →</a>' in r.body and "1–2 / 5줄" in r.body and "앞 2줄" not in r.body
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {"from": ["4"]})
    assert re.findall(r'class="l" id="L(\d+)"', r.body) == ["4", "5"]
    assert re.search(r'id="L4"><a class="bl"', r.body)                    # s3 이어지는 줄이지만 쪽 머리
    prev = ui.esc(codeview.url("edge", "main", "blame", "src/A2.java", **{"from": "2"}))
    assert f'href="{prev}">← 앞 2줄</a>' in r.body and "다음 2줄" not in r.body
    # 미커밋 파일의 커밋본 보기(`wt=0`)는 쪽을 넘어도 이어 간다(리뷰 Minor)
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {"wt": ["0"]})
    nxt0 = ui.esc(codeview.url("edge", "main", "blame", "src/A2.java", wt="0", **{"from": "3"}))
    assert f'href="{nxt0}">다음 2줄 →</a>' in r.body
    # 구간이 하나뿐이면 이동 줄이 없다(종전 화면 그대로)
    monkeypatch.setattr(codeview, "BLAME_CHUNK_LINES", 1000)
    assert 'class="meta bnav"' not in codeview.handle("/code/edge/main/blame/src/A2.java", {}).body


def test_annot_range_seams_with_lead_and_matches_whole_file(hist, monkeypatch):
    """#954 — 구간(`from`·`to`) 띠를 이어 붙이면 파일 전체를 한 번에 받은 것과 같다. 구간 첫 줄이 앞
    구간과 같은 커밋이면 빈 띠고, 앞 줄의 글자 띠가 `lead` 로 따라온다(ANNOT_JS 의 이음새)."""
    path, (s1, s2, s3, s4) = hist
    whole = json.loads(codeview.handle("/code/edge/main/annot/src/A2.java", {}).body)
    assert (whole["from"], whole["to"], whole["total"], whole["lead"]) == (1, 5, 5, "")
    parts = [json.loads(codeview.handle("/code/edge/main/annot/src/A2.java",
                                        {"from": [str(f)], "to": [str(f + 2)]}).body) for f in (1, 4)]
    assert parts[0]["bands"] + parts[1]["bands"] == whole["bands"]
    assert parts[1]["bands"][0] == '<span class="bl" data-o="4"></span>'   # 4번 줄 = s3 이어지는 줄
    assert parts[1]["lead"] == whole["bands"][2] and s3 in parts[1]["lead"]  # 3번 줄(s3 머리) 띠
    assert parts[1]["to"] == 5                                               # 파일 끝에서 잘린다
    # 한 번에 구간 길이를 넘기지 않는다 — 전체를 달라는 요청도 첫 구간만
    monkeypatch.setattr(codeview, "BLAME_CHUNK_LINES", 2)
    big = json.loads(codeview.handle("/code/edge/main/annot/src/A2.java", {"to": ["99"]}).body)
    assert (big["from"], big["to"], len(big["bands"])) == (1, 2, 2)
    # 숫자가 아니거나 범위 밖이어도 깨지지 않는다
    odd = json.loads(codeview.handle("/code/edge/main/annot/src/A2.java", {"from": ["x"], "to": ["-3"]}).body)
    assert odd["from"] == 1 and odd["bands"] == []


def test_annot_script_fetches_visible_chunks_only():
    """#954 — ANNOT_JS 는 파일 전체가 아니라 구간(`data-annot-ch`)마다 받는다: 켜기는 보이는 구간,
    스크롤은 새로 보이는 구간, 힌트는 커서 줄 구간, 점프는 건너갈 구간. 실패한 켜기는 보던 쪽의 blame 페이지로."""
    a = ui.ANNOT_JS
    assert "CH=+a.getAttribute('data-annot-ch')||1000" in a
    assert "'from='+f+'&to='+(f+CH-1)" in a
    assert "Promise.all(ks.map(need))" in a                                  # 켜기 = 보이는 구간
    assert "window.addEventListener('scroll',more,{passive:true})" in a       # 스크롤 = 새로 보이는 구간
    assert "need(chunkOf(n)).then(function(){hint();}" in a                  # 힌트 = 커서 줄 구간
    assert "return wait(q,dir)" in a and "!done[q]&&!bad[q]" in a              # 점프 — 받은 구간은 다시 안 받는다
    assert "if(jp)return true;" in a and "if(g===G&&isOn())jump(dir);" in a    # 기다리는 점프는 하나, 끄거나 스왑되면 그만
    assert "hb.hasAttribute('data-lead')" in a and "b.setAttribute('data-lead','1')" in a   # 임시 글자 띠는 앞 구간으로 확인
    # 리뷰 I1 — 미커밋 스왑(wt.js 가 data-annot 을 걷는다): 켜기는 커밋본 blame 페이지로, 받기는 실패로 기억
    assert "if(!a.getAttribute('data-annot')){location.href=a.getAttribute('href');return;}" in a
    assert "if(!u){bad[k]=1;return Promise.reject(new Error('no-annot'));}" in a
    # 리뷰 I2 — 보이는 줄 걷기 상한은 숨긴 줄(찾기 거름)을 안 센다
    assert "if(r.hidden)continue;\n      c++;" in a
    assert "'from='+(ks[0]*CH+1)" in a                                       # 실패 → 그 쪽 blame 페이지
    assert "if(g!==G)throw new Error('stale')" in a                          # 작업 트리 스왑 뒤 옛 응답은 버린다
    assert "5000줄" not in a and "load()" not in a


def test_line_count_counts_last_line_without_newline():
    """`-L` 이 파일 끝을 넘으면 git 이 실패한다 — 끝 개행이 없는 마지막 줄도 센다."""
    assert [codeview._line_count(d) for d in (b"", b"a", b"a\n", b"a\nb")] == [0, 1, 1, 2]


def test_pick_uses_attached_S_and_lists_only_introducing_commits(hist, monkeypatch):
    path, (s1, s2, s3, s4) = hist
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    r = codeview.handle("/code/edge/main/pick/src/A2.java", {"s": ["removeLocal"], "follow": ["1"]})
    assert any("-SremoveLocal" in a for a in argv)
    assert r.body.count('class="row"') == 1 and s3[:10] in r.body
    r = codeview.handle("/code/edge/main/pick/src/A2.java", {"s": ["-rf"]})
    assert r.code == 200 and any("-S-rf" in a for a in argv)
    r = codeview.handle("/code/edge/main/pick/src/A2.java", {})
    assert 'name="s"' in r.body                                    # 빈 s → 입력 폼


def test_diff_between_two_shas_and_default_b(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"a": [s1], "b": [s3]})
    assert r.code == 200 and 'class="l a"' in r.body and "removeLocal" in r.body and "other" in r.body
    assert "이 시점엔 없음" in r.body   # ref=main(리네임 후) 엔 src/A.java 가 없다 — 0 B 로 뭉개지 않는다
    r = codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3]})   # b 생략 = 현 ref
    assert r.code == 200
    assert codeview.handle("/code/edge/main/diff/src/A2.java", {"a": ["-rf"]}).code == 404
    assert codeview.handle("/code/edge/main/diff/src/A2.java", {"a": ["a..b"]}).code == 404


def test_diff_requires_a_path_and_never_touches_git(hist, monkeypatch):
    path, (s1, s2, s3, s4) = hist
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    assert codeview.handle("/code/edge/main/diff", {"a": [s1], "b": [s2]}).code == 404
    assert codeview.handle("/code/edge/main/diff/", {"a": [s1], "b": [s2]}).code == 404
    assert not any(a and a[0] == "diff" for a in argv)   # git diff 는 한 번도 안 돌았다


def test_parse_blame_strips_trailing_cr():
    sample = ("a" * 40 + " 1 1 1\nauthor h\nauthor-time 1781445811\nauthor-tz +0900\n"
              "filename f\n\tline with crlf\r\n")
    rows = codeview.parse_blame(sample)
    assert rows[0][3] == "line with crlf"


def test_editor_link_only_when_branch_is_checked_out_once(repo, monkeypatch):
    path, (s1, s2) = repo
    _g(path, "worktree", "add", "-q", str(path / ".worktrees" / "fx"), "feature/x")
    r = codeview.handle("/code/edge/feature%2Fx/blob/src/A.java", {})
    assert "편집↗" in r.body and "folder=" in r.body                    # 라벨은 19회차에 「편집↗」
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})          # main 은 본 체크아웃
    assert "편집↗" in r.body
    r = codeview.handle(f"/code/edge/{s2}/blob/src/A.java", {})          # sha 뷰엔 없다
    assert "편집↗" not in r.body
    monkeypatch.setattr(codeview.codeopen, "branch_map", lambda repos=None: {"main": ["/a", "/b"]})
    codeview._BRANCH_MAP_CACHE.clear()   # 앞 렌더가 채운 30초 캐시를 비운다(위생 5)
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})          # 둘이면 모호 → 없음
    assert "편집↗" not in r.body


def test_search_code_kind_hits_and_header_link(repo, monkeypatch):
    """돋보기의 코드 갈래는 latest-develop 워크트리를 rg 로 훑는다(이슈 #1381 ③) — 정확 SHA
    스냅샷이 아니다. 워크트리가 없으면 빈 갈래, 있으면 base 브랜치 blob 링크다."""
    import search
    path, (s1, s2) = repo
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    assert "코드" in search.KINDS
    found = search.search_all("getName")
    assert found["코드"] == []                                          # 워크트리 없음 → 빈 갈래
    codeview.get_snap("edge", s2)
    assert search.search_all("getName")["코드"] == [], "스냅샷이 생겼다고 코드 갈래가 살면 안 된다"
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(path))     # 체크아웃을 latest-develop 으로
    found = search.search_all("getName")
    assert found["코드"] and found["코드"][0]["href"].startswith(
        "/code/edge/main/blob/src/A.java?q=getName#L")            # `q=` 를 싣는다(#390)
    # 이슈 #346: 화면은 `find_all` 의 본문 갈래가 blob 링크를 바로 낸다 — 옛 "코드
    # 검색 화면으로 →" 머리 링크는 탭(본문, 상한 50)이 그 자리를 맡아 없앴다.
    page = search.render_page("getName")
    assert "/code/edge/main/blob/src/A.java?q=getName#L" in page


# ── Task 9: /code A — 좁힘 칸(glob)과 증적 경로 가중 ─────────────────────────

def test_search_form_has_glob_input(repo):
    """좁힐 칸이 화면에 있고 값이 escape 되어 되돌아온다."""
    r = codeview.handle("/code/edge/main", {"q": ["getName"], "g": ['*.java,!"x"']})
    assert r.code == 200
    assert 'name="g"' in r.body and 'id="codeg"' in r.body
    assert 'value="*.java,!&quot;x&quot;"' in r.body


def test_hits_glob_narrows_by_comma_list(repo):
    """`g` 는 쉼표로 갈라 rg `-g` 로 간다 — 자바만·자바+csv."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["2"]})
    assert "src/A.java" in r.body and "data/d.json" in r.body and "data/t.csv" in r.body
    r = codeview.handle("/code/edge/main/hits", {"q": ["2"], "g": ["*.java"]})
    assert "src/A.java" in r.body and "d.json" not in r.body and "t.csv" not in r.body
    r = codeview.handle("/code/edge/main/hits", {"q": ["2"], "g": ["*.java, *.csv"]})
    assert "src/A.java" in r.body and "t.csv" in r.body and "d.json" not in r.body


def test_hits_refetch_url_carries_glob(repo, monkeypatch):
    """준비 중 재조회 URL 에도 좁힘이 실려야 같은 결과로 돌아온다."""
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=0))
    r = codeview.handle("/code/edge/main/hits", {"q": ["x"], "g": ["*.java"]})
    assert 'data-refetch="/code/edge/main/hits?q=x&amp;g=%2A.java"' in r.body


def test_hits_evidence_paths_rank_last(repo):
    """증적 로그(`evidence/`·`docs/superpowers/evidence/`)는 코드 뒤로 민다 —
    경로 정렬로는 `docs/…`·`evidence/…` 가 `src/…` 앞에 온다."""
    path, _shas = repo
    _commit(path, "ev", **{
        "docs/superpowers/evidence/2026-09-05-x/run.log": "needle9\n",
        "evidence/2026-09-05-y/out.diff": "needle9\n",
        "src/Z.java": "// needle9\n"})
    r = codeview.handle("/code/edge/main/hits", {"q": ["needle9"]})
    i_src = r.body.index("Z.java")
    i_ev = r.body.index("out.diff")
    i_docs = r.body.index("run.log")
    assert i_src < i_ev and i_src < i_docs
    assert i_docs < i_ev                                    # 가중 안에서는 경로순


def test_code_js_sends_glob_and_is_noop_without_it():
    """JS 는 `#codeg` 가 있으면 `g` 를 실어 보내고, 없는 화면(/search)에서는
    그 부분이 통째로 건너뛰어진다 — `if(g&&g.value)` 가드."""
    src = ui.CODE_JS
    assert "getElementById('codeg')" in src
    assert "p.set('g',g.value)" in src
    assert "if(g&&g.value)" in src
    # 좁힘 칸 입력도 본 입력과 같은 디바운스로 go() 를 다시 돈다
    # (값은 한 자리 `DEBOUNCE` — `/code` 150ms, `/search` 20ms, 이슈 #1381 ④)
    assert src.count("setTimeout(go,DEBOUNCE)") >= 2


# ── Task 10: /code B — 매치 중심 스니펫·파일별 접기·경로 펼침·전체 경로 ─────

def test_hits_snippet_shows_match_without_scrolling(repo):
    """매치 앞 40자부터 보낸다 — 폰 344px 안에 매치가 든다."""
    path, _shas = repo
    _commit(path, "long", **{"src/L.java": "x" * 200 + " needle7 " + "y" * 200 + "\n"})
    r = codeview.handle("/code/edge/main/hits", {"q": ["needle7"]})
    assert '<span class="ln">1</span>…' + "x" * 39 + " <mark>needle7</mark> " in r.body
    assert "x" * 40 not in r.body                                # 앞이 잘렸다


def test_hits_fold_per_file_first_five_open(repo):
    path, _shas = repo
    _commit(path, "many", **{f"m/F{i}.txt": "needle8\n" for i in range(7)})
    r = codeview.handle("/code/edge/main/hits", {"q": ["needle8"]})
    ids = re.findall(r'id="(hf-main-\d+)"( checked)?', r.body)
    assert len(ids) == 7 and sum(1 for _i, c in ids if c) == codeview.HITS_OPEN_FILES
    assert 'for="hf-main-0"' in r.body and "hits-file" not in r.body


def test_hits_path_fold_opens_when_body_has_no_hits(repo):
    """파일명으로 찾으면 본문은 0건 — 경로 일치가 답의 전부라 접혀 있으면
    "없다" 로 읽힌다(실측 `ClusterSseEmitterService.java`)."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["notes"]})    # 경로만 맞는다
    assert 'id="ph-main" checked' in r.body
    r = codeview.handle("/code/edge/main/hits", {"q": ["A"]})        # 경로+본문 둘 다
    assert 'id="ph-main"' in r.body and 'id="ph-main" checked' not in r.body


def test_hits_path_is_full_with_head_span(repo):
    """서버는 전체 경로를 보내고 앞을 span 으로만 표시한다 — 접는 건 폰 CSS 몫."""
    path, _shas = repo
    _commit(path, "deep", **{"a/b/c/d/e.java": "needle6\n"})
    r = codeview.handle("/code/edge/main/hits", {"q": ["needle6"]})
    # 「/」 뒤 `<wbr>` 는 폰 줄바꿈을 경로 마디로 모은다(#760 G4-15) — 글자는 그대로 전체 경로다.
    assert ('<span class="phead">a/<wbr>b/<wbr></span>'
            '<span class="ptail">c/<wbr>d/<wbr>e.java</span>') in r.body
    assert "…/" not in r.body                                    # 서버는 안 접는다


def test_mark_css_is_scoped_and_path_head_hidden_on_phone():
    """위생 6 — `mark{}` 요소 선택자는 전 화면 전역이다. 폰에서만 경로 앞을 숨긴다."""
    css = ui.CSS
    assert "\nmark{" not in css and "#hits mark,.code mark{" in css
    assert "@media (max-width:700px){.hits-path .phead{display:none}" in css
    assert '.hits-path .phead+.ptail::before{content:"…/"' in css


# ── Task 11: /code C — 긴 파일 읽기(찾기·아웃라인·stat+8KB) ─────────────────

def _spy_open(monkeypatch, suffix):
    """`suffix` 로 끝나는 파일의 바이너리 read 크기를 기록한다 — "얼마나 읽었나" 를 잰다."""
    import builtins
    real_open = builtins.open
    reads = []

    class Spy:
        def __init__(self, f):
            self.f = f

        def read(self, n=-1):
            b = self.f.read(n)
            reads.append(len(b))
            return b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return self.f.__exit__(*a)

    def spy_open(file, mode="r", *a, **k):
        f = real_open(file, mode, *a, **k)
        if isinstance(file, str) and file.endswith(suffix) and "b" in mode:
            return Spy(f)
        return f
    monkeypatch.setattr(builtins, "open", spy_open)
    return reads


def test_blob_outline_lists_symbols_in_line_order_with_anchors(repo):
    """아웃라인은 `.symbols` 에서 그 경로의 심볼만 — 줄 순서, `#L<n>` 앵커, 화면 파일 행(X)은 뺀다."""
    path, _ = repo
    _commit(path, "outline", **{
        "src/Outline.java": "public class Outline {\n"
                            "    public void zeta() {}\n"
                            "    private int alpha(int x) { return x; }\n"
                            "}\n",
        "ui/s.xml": '<w2:window xmlns:w2="x">\n<w2:grid id="gridA"/>\n</w2:window>\n'})
    _unpack()
    r = codeview.handle("/code/edge/main/blob/src/Outline.java", {})
    assert r.code == 200 and "아웃라인" in r.body
    outl = r.body.split('class="outl"')[1].split("</div>")[0]
    assert 'href="#L1"' in outl and 'href="#L2"' in outl and 'href="#L3"' in outl
    assert outl.index("zeta") < outl.index("alpha")                 # 이름순이 아니라 줄순
    r = codeview.handle("/code/edge/main/blob/ui/s.xml", {})
    outl = r.body.split('class="outl"')[1].split("</div>")[0]
    assert "gridA" in outl and 'href="#L2"' in outl
    assert "s.xml" not in outl                                       # X 행(파일 자신)은 안 싣는다


def test_blob_without_index_has_find_bar_but_no_outline(repo, monkeypatch):
    """옛 스냅샷(`symbols=None`)이면 아웃라인만 빠지고 찾기 칸·본문은 그대로다."""
    _unpack()
    real = codecache.glance
    monkeypatch.setattr(codecache, "glance", lambda k, s: dataclasses.replace(real(k, s), symbols=None))
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert r.code == 200 and "아웃라인" not in r.body
    assert 'id="codef"' in r.body and 'id="L2"' in r.body


def test_blob_find_filters_lines_server_side(repo):
    """`?f=` 는 JS 없이 서버가 줄을 거른다(부분 문자열·대소문자 무시) — 앵커는 원래 줄 번호."""
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"f": ["return"]})
    assert r.code == 200
    assert r.body.count('class="l" id="L') == 1 and 'id="L2"' in r.body
    assert 'id="codef"' in r.body and 'name="f"' in r.body and 'value="return"' in r.body
    assert "3줄 중 1줄" in r.body
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"f": ["RETURN"]})
    assert 'id="L2"' in r.body
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"f": ["nope-zzz"]})
    assert r.body.count('class="l" id="L') == 0 and "3줄 중 0줄" in r.body
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"f": ["  "]})
    assert r.body.count('class="l" id="L') == 3 and "줄 중" not in r.body   # 공백뿐이면 필터 없음


def test_blob_binary_reads_only_head_and_sizes_by_stat(repo, monkeypatch):
    """86MB `.onnx` 를 "이진 파일" 두 줄 그리려고 통째로 올리지 않는다(위생 3) —
    크기는 `os.stat`, 판정은 앞 8KB."""
    path, _ = repo
    _commit(path, "onnx", **{"model/big.onnx": b"\x00" * 40_000})
    codeview.get_snap("edge", _g(path, "rev-parse", "HEAD"))       # 스냅샷은 스파이 전에
    reads = _spy_open(monkeypatch, "big.onnx")
    r = codeview.handle("/code/edge/main/blob/model/big.onnx", {})
    assert r.code == 200 and "이진 파일" in r.body and "40,000 B" in r.body
    assert reads and sum(reads) <= 8192


def test_blob_text_over_budget_reads_only_budget(repo, monkeypatch):
    """텍스트도 예산(`CODE_VIEW_MAX_BYTES`)까지만 읽는다 — 크기 표시는 stat 값."""
    path, _ = repo
    _commit(path, "bigtxt", **{"notes/big.txt": ("x" * 99 + "\n") * 300})   # 30,000 B
    codeview.get_snap("edge", _g(path, "rev-parse", "HEAD"))
    monkeypatch.setattr(codeview, "CODE_VIEW_MAX_BYTES", 12_000)
    reads = _spy_open(monkeypatch, "big.txt")
    r = codeview.handle("/code/edge/main/blob/notes/big.txt", {})
    assert r.code == 200 and "잘림" in r.body and "30,000 B" in r.body
    assert sum(reads) <= 12_000


def test_blob_js_contract(repo):
    """찾기 JS 는 서버 왕복 없이 줄을 숨기고, 이진 파일 화면엔 실리지 않는다."""
    src = ui.BLOB_JS
    assert "getElementById('codef')" in src and "hidden" in src and "150" in src
    assert "fetch(" not in src
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert "getElementById('codef')" in r.body
    r = codeview.handle("/code/edge/main/blob/bin/blob.bin", {})
    assert "getElementById('codef')" not in r.body


# ── Task 12: /code D — 들어오는 길 ──────────────────────────────────────────

@pytest.fixture
def landing(repo, monkeypatch):
    """랜딩은 등록 저장소 **전부**에 git 을 부른다 — 테스트는 edge 하나로 좁혀
    실 claude-home 체크아웃을 읽지 않는다(conftest 격리는 캐시 디렉터리에만 듣는다,
    R29 수용)."""
    codeview._BRANCH_MAP_CACHE.clear()   # 랜딩이 _branch_map 을 쓴다 — 앞 테스트의 30초 캐시를 비운다(위생 5, R24)
    monkeypatch.delitem(config.MERGE_REPOS, "claude")
    # 워크트리 셈(이슈 #695 M)은 `livediff.worktrees()` = `CODE_OPEN_REPOS` 를 훑는다 —
    # 실 `~/.claude`·EdgeSquare 에 `git worktree list` 를 대지 않게 임시 저장소로 좁힌다.
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo[0]),))
    return repo


def _row(body, sha):
    """스냅샷 행 하나 — href 부터 그 행의 `</a>` 까지. 고정 폭 창(`[:500]`)은 안 된다:
    `_recent_shas` 가 mtime 역순이라 나중에 만든 bogus 가 **첫 행**(193자)이고,
    500자 창엔 뒤따르는 행의 `class="ts"` 가 새어 든다."""
    i = body.index(f'href="/code/edge/{sha}"')
    return body[i:body.index("</a>", i)]


def _dated_branch(path, name, msg, date):
    """HEAD 트리로 커밋 시각을 박은 커밋을 만들어 브랜치 name 을 세운다(HEAD 는
    안 움직인다) — 픽스처의 두 커밋은 같은 초에 만들어져 순서를 못 가른다."""
    tree = _g(path, "rev-parse", "HEAD^{tree}")
    env = {**_ENV, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    sha = subprocess.run(["git", "-C", str(path), "commit-tree", tree, "-p", "HEAD", "-m", msg],
                         check=True, capture_output=True, text=True, env=env).stdout.strip()
    _g(path, "branch", name, sha)
    return sha


def test_code_is_in_subnav_next_to_verdict():
    """R15 — /search 머리의 "코드 검색 화면으로 →" 는 Task 7 이 뺐다. 왼쪽 메뉴
    (SUBNAV → 드로어·홈 타일)가 /search 에서 /code 로 가는 입구다.

    이웃은 두 번 바뀌었다 — 워크트리(/work)가 이슈 #354 에서 접히며 판정
    (/verdict)이 됐고, 그 판정마저 실사용 0 으로 되접혀 지금은 머지 큐다."""
    assert ("/code", "코드") in [(p, l) for p, l, _ic
                                  in ui.SUBNAV["/issues"]]
    assert ui.GROUP["/code"] == "/issues"
    paths = [p for p, _l, _ic in ui.SUBNAV["/issues"]]
    assert paths.index("/code") - paths.index("/merge") == 1     # 머지 큐 바로 옆
    assert 'href="/code"' in ui.drawer("/search")                # /search 에서도 닿는다


def test_every_code_page_lights_the_code_chip(landing):
    on = '<a class="chip on" href="/code" aria-current="page">코드</a>'
    for raw, q in (("/code", {}), ("/code/edge/main", {"q": ["getName"]}),
                   ("/code/edge/main/tree", {}), ("/code/edge/main/blob/src/A.java", {}),
                   ("/code/edge/nope-ref", {})):
        r = codeview.handle(raw, q)
        assert on in r.body, raw
        assert 'class="chip on" href="/work"' not in r.body, raw


def test_landing_lists_branches_newest_first_with_worktree_mark(landing):
    """워크트리가 잡은 브랜치(main=본 체크아웃·feature/x)가 먼저, 그 밖은 뒤 —
    **각 묶음 안**은 최근 커밋 순이다(이슈 #695 M: 지금 일하는 자리가 위)."""
    path, (s1, s2) = landing
    _dated_branch(path, "old/one", "oldest", "2020-01-01T00:00:00+09:00")
    _dated_branch(path, "hot", "hottest", "2030-01-01T00:00:00+09:00")
    _g(path, "worktree", "add", "-q", str(path / ".worktrees" / "fx"), "feature/x")
    r = codeview.handle("/code", {})
    assert r.code == 200
    body = r.body
    assert 'href="/code/edge/hot/changes"' in body and 'href="/code/edge/old%2Fone/changes"' in body   # 브랜치 목록 → 변경 파일
    i_hot, i_main = body.index('href="/code/edge/hot/changes"'), body.index('href="/code/edge/main/changes"')
    i_fx, i_old = body.index('href="/code/edge/feature%2Fx/changes"'), body.index('href="/code/edge/old%2Fone/changes"')
    assert i_main < i_hot and i_fx < i_hot                    # 워크트리 묶음이 먼저
    assert i_hot < i_old                                      # 그 밖 묶음 안은 최근 커밋 순
    assert "hottest" in body and "oldest" in body and 'class="ts"' in body   # 제목·시각
    assert "워크트리 fx" in body                                              # 워크트리가 잡은 브랜치
    assert "워크트리 repo" in body                                            # main 은 본 체크아웃


def test_landing_keeps_worktree_held_branch_beyond_the_cap(landing):
    """오래된 브랜치를 잡은 워크트리는 시각순 상위 20 밖이어도 랜딩에 선다 — 상한을
    분할 앞에 두면 「워크트리 먼저」 약속이 깨진다(독립 리뷰 실측: 워크트리 5개 중 3개 부재)."""
    path, _ = landing
    _dated_branch(path, "old/held", "old held", "2019-01-01T00:00:00+09:00")
    wt = path.parent / "oldwt"
    _g(path, "worktree", "add", "-q", str(wt), "old/held")
    for i in range(25):
        _dated_branch(path, f"n{i:02d}", f"s{i:02d}", f"2030-01-{i + 1:02d}T00:00:00+09:00")
    codeview._BRANCH_MAP_CACHE.clear()
    body = codeview.handle("/code", {}).body
    assert "워크트리 oldwt" in body
    assert 'href="/code/edge/old%2Fheld/changes"' in body
    # 잡히지 않은 묶음은 안 칠 때 여전히 20 — 25개 중 n00~n04 는 숨은 줄(`data-more hidden`)로만 실린다(칠 때 걸리게,
    # 이슈 #1374 결정 46·83)
    assert 'href="/code/edge/n05/changes" data-ref="n05" data-repo="edge" data-f="n05">' in body
    assert 'href="/code/edge/n04/changes" data-ref="n04" data-repo="edge" data-f="n04" data-more hidden>' in body


def test_landing_branches_cap_20_and_skip_symref(landing):
    """symref(origin/HEAD)가 **상위 20 안에 들 때도** 20행 — 실 저장소에선 origin/HEAD
    가 가리키는 develop 이 늘 최신이라 8번째 줄에 선다. origin/main 을 최신 sha(b21)
    에 두어 그 모양을 재현한다(HEAD(2026) 에 두면 symref 가 상위권 밖으로 밀려
    `--count` 가 symref 앞에서 자르는 결함을 못 잡는다)."""
    path, (s1, s2) = landing
    for i in range(22):
        _dated_branch(path, f"b{i:02d}", f"subj{i:02d}", f"2030-01-{i + 1:02d}T00:00:00+09:00")
    _g(path, "update-ref", "refs/remotes/origin/main", "b21")     # symref 대상이 상위 20 안에 든다
    _g(path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    codeview._BRANCH_MAP_CACHE.clear()
    body = codeview.handle("/code", {}).body
    held = sum(1 for _n, ps in codeview._branch_map(str(path)).items() if ps)
    # 상한 20 은 워크트리가 잡지 않은 묶음에만 — 잡힌 브랜치(본 체크아웃 포함)는 그 위에 더 선다. 20 밖은 숨은 줄
    # (`data-more hidden`)로 실려 칠 때만 걸린다(이슈 #1374 결정 46·83)
    rows = re.findall(r'<a class="row" href="/code/edge/[^"]*"[^>]*>', body)
    assert len([r for r in rows if "data-more" not in r]) == 20 + held
    assert 'href="/code/edge/b21/changes"' in body and 'href="/code/edge/origin%2Fmain/changes"' in body
    for b in ("b02", "b00"):                                                     # origin/main 이 한 자리 먹는다
        assert f'href="/code/edge/{b}/changes" data-ref="{b}" data-repo="edge" data-f="{b}" data-more hidden>' in body
    assert 'href="/code/edge/origin/' not in body and 'href="/code/edge/origin%2FHEAD/' not in body
    assert "다른 브랜치 " in body and "<details" in body                              # 5개 뒤는 접이(이슈 #695 M)


def test_landing_recent_snapshot_shows_subject_and_time(landing):
    path, (s1, s2) = landing
    codeview.get_snap("edge", s2)
    bogus = "deadbeef" * 5                                   # 저장소에서 사라진 sha 의 스냅샷
    os.makedirs(os.path.join(config.CODE_CACHE_ROOT, "edge", bogus))
    r = codeview.handle("/code", {})
    row = _row(r.body, s2)
    assert "second" in row and 'class="ts"' in row
    row = _row(r.body, bogus)
    assert "스냅샷 있음" in row and 'class="ts"' not in row


def test_landing_git_failure_is_a_card_note_not_a_500(landing, monkeypatch):
    def boom(*a, **k):
        raise gitlog.GitError("git 죽음")
    monkeypatch.setattr(gitlog, "_git", boom)
    r = codeview.handle("/code", {})
    assert r.code == 200 and "브랜치 목록 실패" in r.body and 'name="ref"' in r.body


def test_search_form_shows_refs_input(repo):
    r = codeview.handle("/code/edge/main", {"q": ["getName"], "refs": ["feature/x"]})
    assert 'id="coderefs" name="refs"' in r.body and 'value="feature/x"' in r.body
    assert 'type="hidden" id="coderefs"' not in r.body
    tag = r.body[r.body.index('id="coderefs"'):][:220]
    assert "placeholder=" in tag and "8개" in tag


def test_code_js_and_css_for_refs_input():
    """`#coderefs` 는 CODE_JS 가 값을 모으고 change 마다 다시 도는 진짜 칸이고,
    CSS 는 그 칸에 자리를 준다. **자리를 wrap 에 맡기지 않는다**(이슈 #390) — 폭이
    줄면 순서가 뒤집혀 폰에서 검색 단추가 이 칸 위에 섰다(실측 y=363 vs 418).
    지금은 「범위」 격자 한 칸이고, 폰에서 격자가 1열로 접힌다."""
    src = ui.CODE_JS
    assert "getElementById('coderefs')" in src and "p.set('refs',refs.value)" in src   # 기존 계약
    assert src.count("addEventListener('change',go)") >= 2      # 정규식 체크박스 + refs 칸
    # /search·파일 안 찾기·pick·diff 가 함께 쓰는 맨 `.codebar` 는 그대로 wrap 이다
    rule = ui.CSS[ui.CSS.index(".codebar{"):]
    assert "flex-wrap:wrap" in rule[:rule.index("}")]
    # /code 폼만 블록으로 되돌리고 줄을 손으로 나눈다 — 옛 wrap 규칙은 남아 있으면 안 된다
    assert ".codebar #coderefs{" not in ui.CSS, "wrap 시절 규칙이 격자 안에서 순서를 뒤집는다"
    assert ".codebar.codefind{display:block}" in ui.CSS
    assert ".codefind .cb-main{display:flex" in ui.CSS
    assert ".codefind .cb-grid{display:grid;grid-template-columns:1fr 1fr" in ui.CSS
    assert "@media (max-width:700px){.codefind .cb-grid{grid-template-columns:1fr}}" in ui.CSS


def test_search_form_puts_value_fields_in_a_scope_fold(repo):
    """값 칸 넷은 「범위」 접이 안이고, 첫 줄에는 질의·손잡이 셋·단추만 남는다."""
    r = codeview.handle("/code/edge/main", {"q": ["getName"]})
    body = r.body
    main = body[body.index('<div class="cb-main">'):body.index('<details class="cb-adv"')]
    for ident in ('id="codeq"', 'id="codecase"', 'id="codeword"', 'id="codere"'):
        assert ident in main, ident
    grid = body[body.index('<div class="cb-grid">'):body.index("</details>")]
    for ident in ('id="codeg"', 'id="codech"', 'id="coderefs"', 'id="codeall"'):
        assert ident in grid, ident
    # 값이 하나도 없으면 접혀 있고 배지도 없다
    assert '<details class="cb-adv">' in body and 'class="badge"' not in body


def test_scope_fold_opens_and_counts_when_a_value_is_set(repo):
    """접힌 좁힘이 결과를 줄이면 사용자는 줄어든 이유를 읽을 자리가 없다 — 값이
    있으면 열어서 내고, 배지가 켜진 칸 수를 말한다."""
    r = codeview.handle("/code/edge/main", {"q": ["getName"], "g": ["*.java"],
                                            "refs": ["feature/x"]})
    assert '<details class="cb-adv" open>' in r.body
    assert '<span class="badge">2</span>' in r.body


def test_case_handle_keeps_all_three_values(repo):
    """대소문자는 `자동/구분/무시` 세 값이다 — 손잡이 모양이 바뀌어도 값 공간을
    줄이면 기능 축소다. id·name 도 그대로여야 CODE_JS 와 /search 가 계속 문다."""
    r = codeview.handle("/code/edge/main", {"q": ["getName"], "c": ["i"]})
    sel = r.body[r.body.index('<select class="tbtn" id="codecase"'):]
    sel = sel[:sel.index("</select>")]
    assert 'name="c"' in sel
    assert sel.count("<option") == 3
    assert 'value=""' in sel and 'value="s"' in sel and 'value="i" selected' in sel


def test_search_page_declares_the_query_as_its_recent_chip_name(repo):
    """최근 화면 칩 이름(이슈 #390 보정 2) — h1 이 고정 "코드" 라, 안 대면 질의가
    다른 두 방문이 둘 다 "코드" 칩으로 선다(라이브 실측)."""
    a = codeview.handle("/code/edge/main", {"q": ["getName"], "w": ["1"]}).body
    b = codeview.handle("/code/edge/main", {"q": ["public"]}).body
    assert 'data-recent="코드 · getName"' in a
    assert 'data-recent="코드 · public"' in b
    # 질의가 없으면 안 댄다 — RECENT_JS 가 종전대로 h1 로 떨어진다(낱말 자체는
    # 그 스크립트 본문에 늘 있으니 `.top` 태그로 잰다)
    assert '<div class="top">' in codeview.handle("/code/edge/main", {}).body


def test_diff_defaults_to_previous_commit_of_the_file(hist, monkeypatch):
    """a 를 안 주면 빈 폼이 아니라 '이 파일의 직전 커밋 대비' 가 바로 뜬다(spec D8 E)."""
    path, (s1, s2, s3, s4) = hist
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    r = codeview.handle(f"/code/edge/{s3}/diff/src/A.java", {})
    assert r.code == 200
    assert ("log", "-n", "2", "--format=%H", s3, "--", ":(literal)src/A.java") in argv   # 보는 ref 기준
    assert f'value="{s2}"' in r.body                                  # a 칸이 직전 커밋으로 채워졌다
    assert 'class="l a"' in r.body and "removeLocal" in r.body        # s2→s3 의 추가 줄이 한 번에 보인다
    assert "기본값" in r.body                                          # 기본값임을 머리에 말한다


def test_diff_first_commit_of_file_shows_notice_not_empty_form(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle(f"/code/edge/{s1}/diff/src/A.java", {})       # s1 이 이 경로의 첫 커밋
    assert r.code == 200 and "직전 커밋이 없다" in r.body
    assert 'name="a"' in r.body                                        # 폼은 남아 손으로 고를 수 있다
    r = codeview.handle("/code/edge/main/diff/src/A2.java", {})        # 리네임 후 이름 — --follow 없인 커밋 1개
    assert r.code == 200 and "직전 커밋이 없다" in r.body


def test_blame_band_links_to_that_commits_diff_of_this_file(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {})
    want = codeview.url("edge", "main", "diff", "src/A2.java", a=f"{s3}^", b=s3)
    assert f'href="{ui.esc(want)}"' in r.body                         # removeLocal 줄의 띠
    assert f'href="/git/edge/{s3}"' not in r.body                     # 옛 목적지는 diff 머리로 옮겨 갔다


def test_diff_of_root_commit_compares_against_empty_tree(hist):
    """blame 띠가 준 `<루트 sha>^` 는 부모가 없다 — /git 처럼 빈 트리 대비로 본다."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"a": [f"{s1}^"], "b": [s1]})
    assert r.code == 200 and 'class="l a"' in r.body and "getName" in r.body
    assert "빈 트리" in r.body
    assert f'href="/git/edge/{s1}"' in r.body                         # 커밋 전체로 가는 길은 diff 머리에


def test_diff_head_links_the_whole_commit(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"a": [s1], "b": [s3]})
    assert f'href="/git/edge/{s3}"' in r.body


# ── Task 14 위생: pick 토글·branch_map 캐시·blame 1회 읽기·BINARY_EXT·pygments·JS ──

def test_pick_has_follow_toggle(repo):
    """위생 4 — `follow=1` 의 화면 입구. 기록(`render_log`) 과 같은 「옛 이름까지」 칩(#747)."""
    r = codeview.handle("/code/edge/main/pick/src/A.java", {"s": ["getName"]})
    assert r.code == 200 and re.search(r'<a class="chip" [^>]*aria-label="옛 이름까지 \(꺼짐\)"[^>]*>옛 이름까지</a>',
                                       r.body)
    assert "pick/src/A.java?s=getName&amp;follow=1" in r.body
    r = codeview.handle("/code/edge/main/pick/src/A.java", {"s": ["getName"], "follow": ["1"]})
    assert re.search(r'<a class="chip on" [^>]*aria-label="옛 이름까지 \(켜짐\)"[^>]*>옛 이름까지</a>', r.body)


def test_extra_actions_caches_branch_map(repo, monkeypatch):
    """위생 5 — 같은 저장소의 두 렌더가 `git worktree list` 를 한 번만 띄운다."""
    path, (s1, s2) = repo
    calls = []
    monkeypatch.setattr(codeview.codeopen, "branch_map",
                        lambda repos=None: calls.append(1) or {"main": [str(path)]})
    codeview._BRANCH_MAP_CACHE.clear()
    spec = dict(config.merge_repo("edge"), key="edge")
    a = codeview.extra_actions(spec, "main", s2, "src/A.java")
    b = codeview.extra_actions(spec, "main", s2, "src/A.java")
    assert a == b and a and len(calls) == 1


def test_blame_reads_blob_once(repo, monkeypatch):
    """위생 7 — 줄 수 판정과 머리글 크기가 같은 바이트를 두 번 읽었다."""
    calls = []
    real = codeview.read_blob
    monkeypatch.setattr(codeview, "read_blob", lambda *a: calls.append(1) or real(*a))
    r = codeview.handle("/code/edge/main/blame/src/A.java", {})
    assert r.code == 200 and len(calls) == 1


def test_binary_ext_only_takes_star_dot_patterns():
    """위생 10 — `lstrip("*.")` 은 글자집합 strip 이라 `**/*.bin` 을 `/*.bin` 으로
    만든다. `*.<ext>` 꼴만 확장자다(이미지는 뷰어가 따로 연다)."""
    assert codeview._binary_ext(["*.tar.gz", "*.zip", "*.png", "**/*.bin"]) == {"tar.gz", "zip"}


def test_code_lines_survives_pygments_runtime_error(monkeypatch):
    """위생 11 — lexer·formatter 의 런타임 예외가 `handle()` 까지 새면 페이지가
    통째로 '조회 실패' 다. 평문 폴백 + 안내문이 맞다."""
    import pygments

    def boom(*a, **k):
        raise RuntimeError("lexer exploded")
    monkeypatch.setattr(pygments, "highlight", boom)
    lines, mode = codeview.code_lines("A.java", "class A {}\n")
    assert mode == "nohl-error" and len(lines) == 1 and 'id="L1"' in lines[0]
    assert "pygments 오류" in codeview._code_block(lines, mode)


def test_code_js_refetches_on_empty_input():
    """위생 34(R16) — 빈 입력은 `#hits` 를 비우지 않고 조각을 다시 받는다.
    /search 는 최근 카드(spec D7), /code 는 빈 뿌리가 돌아와 동작 동일."""
    assert "box.innerHTML=''" not in ui.CODE_JS
    assert "run(base)" in ui.CODE_JS


def test_blob_js_forwards_line_anchor_to_edit_link():
    """spec 4-4 — 서버는 #L<n> 을 못 본다. BLOB_JS 가 편집 링크 payload 의 openFile 에
    `:행:1` 을 끼우고, hashchange 마다 다시 한다(앵커 없으면 원래 링크)."""
    js = ui.BLOB_JS
    assert 'a[href*="gotoLineMode"]' in js
    assert "'hashchange'" in js
    assert "openFile" in js and "':1'" in js


def test_code_url_line_contract_if_diff_report_present():
    """JS 가 덧쓰는 자리가 실제 URL 규약과 같은지 — diff_report 가 있는 머신에서만."""
    if codeview.dr is None:
        pytest.skip("diff_report 없음")
    u = codeview.dr.code_url("https://h:8443", "/repo", "a/b.py", 12)
    payload = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)["payload"][0]
    assert '["gotoLineMode", "true"]' in payload and ":12:1" in payload
    u0 = codeview.dr.code_url("https://h:8443", "/repo", "a/b.py", None)
    assert "gotoLineMode" in u0 and ":1\"" not in u0


# ── Task 3: 검색 손잡이(대소문자·단어)·총계·더 보기 ────────────────────────

@pytest.fixture
def pagerepo(repo):
    """한 페이지(`HITS_PAGE`=300줄)를 넘는 히트를 내는 저장소.

    `grep` 은 파일당 `HITS_PER_FILE`(3)줄까지만 세므로 줄이 아니라 **파일 수**로
    넘겨야 한다 — 105파일 × 3줄 = 315줄. 1페이지 300(f000~f099) · 2페이지
    15(f100~f104)로 갈린다. 300줄을 진짜로 넘겨야 하는 이유: `max_lines` 를 안
    키우는 변이가 기본값 300 으로 떨어지는데, 히트가 300 미만인 가짜 페이지
    크기로는 그 변이가 그대로 통과한다(실측 근거는 Task 3 보고).
    """
    path, _shas = repo
    files = {f"pg/f{i:03d}.java": "".join(f"  int v{j} = PAGEHIT + {j};\n" for j in range(3))
             for i in range(105)}
    _commit(path, "[#380] paging fixture", **files)
    return path


def test_search_form_has_case_and_word_controls(repo):
    r = codeview.handle("/code/edge/main", {})
    assert r.code == 200
    assert 'id="codecase"' in r.body
    assert 'id="codeword"' in r.body


def test_opts_param_reads_case_word_off():
    assert codeview._opts_param({"c": ["i"], "w": ["1"], "off": ["300"],
                                 "ch": ["  develop  "]}) == {
        "case": "i", "word": True, "off": 300, "ch": "develop"}


def test_opts_param_rejects_garbage():
    """모르는 값은 기본으로 접는다 — 400 을 내지 않는다(조각 계약)."""
    assert codeview._opts_param({"c": ["zz"], "off": ["-5"]}) == {
        "case": "auto", "word": False, "off": 0, "ch": ""}
    assert codeview._opts_param({"off": ["99999"]})["off"] == codeview.OFF_MAX
    assert codeview._opts_param({})["off"] == 0


def test_tail_shows_total_when_truncated(pagerepo, monkeypatch):
    """잘렸으면 총계를 낸다 — '300줄까지 표시' 가 아니라 '중 1–300'."""
    monkeypatch.setattr(codecache, "count", lambda *a, **k: (16093, 3348))
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"]})
    assert "16,093줄 · 3,348파일 중 1–300" in r.body
    assert "더 보기" in r.body
    assert "더 좁혀라" not in r.body


def test_total_stands_at_the_head_of_the_fragment(pagerepo, monkeypatch):
    """총계는 `#hits` 의 **맨 앞**에도 선다(이슈 #390 보정 1). 꼬리에만 두면 300줄을
    다 스크롤해야 잘렸다는 걸 안다 — 실측: 데스크톱 문서 4,449px 중 y=4,335(98%).
    꼬리는 그대로 둔다: 끝까지 읽은 사람도 같은 수를 봐야 한다."""
    monkeypatch.setattr(codecache, "count", lambda *a, **k: (16093, 3348))
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"]})
    head = r.body[:r.body.index('class="card hits"')]
    assert 'class="hitshead"' in head
    assert "16,093줄 · 3,348파일 중 1–300" in head
    assert ">더 보기 →</a>" in head
    assert r.body.count("16,093줄 · 3,348파일 중 1–300") == 2      # 머리 + 꼬리


def test_head_and_page_nav_share_one_more_url(pagerepo):
    """같은 단추가 두 자리에 선다 — 주소를 두 곳에서 지으면 한쪽만 손잡이를 잃는다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "c": ["i"], "w": ["1"]})
    head = re.search(r'<a class="morelink" data-page href="([^"]+)">', r.body).group(1)
    tail = re.search(r'<a class="btn" data-page href="([^"]+)">더 보기<', r.body).group(1)
    assert head == tail and "off=300" in head and "c=i" in head and "w=1" in head


def test_no_head_when_there_is_nothing_to_count(repo):
    """0건 카드는 이미 맨 위다 — 그 위에 빈 머리를 하나 더 세우면 같은 말을 두 번 한다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["ZZNOTHINGZZ"]})
    assert "일치 없음" in r.body and 'class="hitshead"' not in r.body


def test_head_names_each_section_when_there_are_several(pagerepo, monkeypatch):
    """절이 여럿이면 머리도 절마다 한 칸이다 — 이름이 없으면 어느 절의 수인지 모른다."""
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(pagerepo))
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "repos": ["claude:main"]})
    head = r.body[:r.body.index('class="card hits"')]
    assert head.count('class="tot"') == 2
    assert "EdgeSquare · main" in head and "claude-home · main" in head


def test_count_not_called_when_not_truncated(repo, monkeypatch):
    """안 잘렸으면 이미 정확한 수를 안다 — rg 를 한 번 더 돌리지 마라."""
    called = []
    monkeypatch.setattr(codecache, "count", lambda *a, **k: called.append(1))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"]})
    assert "<mark>getName</mark>" in r.body        # 히트는 났다(빈 갈래가 아니다)
    assert called == []


def test_more_link_carries_all_opts(pagerepo):
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "c": ["i"], "w": ["1"]})
    assert "더 보기" in r.body
    assert "off=300" in r.body and "c=i" in r.body and "w=1" in r.body


def test_page_two_returns_hits_beyond_the_first_page(pagerepo):
    """더 보기는 빈 장을 내면 안 된다 — `skip` 만 키우고 `max_lines` 를 그대로 두면
    잘림 판정이 버린 줄까지 세어 2페이지가 0건이 된다(실측)."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "off": ["300"]})
    assert "/code/edge/main/blob/pg/f100.java" in r.body
    assert "pg/f099.java" not in r.body            # 1페이지 몫을 또 내지 않는다
    assert "이전" in r.body


def test_last_page_tail_shows_range_not_page_count(pagerepo):
    """마지막 장은 안 잘린다 — 그때 페이지 줄 수를 총계처럼 내면 거짓말이다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "off": ["300"]})
    assert "301–315" in r.body
    assert "더 보기" not in r.body


def test_path_fold_only_on_the_first_page(repo):
    """`path_hits` 는 페이지마다 같은 목록을 낸다 — 2페이지 이후엔 접이를 안 낸다."""
    assert "경로 일치" in codeview.handle("/code/edge/main/hits", {"q": ["src/A"]}).body
    r2 = codeview.handle("/code/edge/main/hits", {"q": ["src/A"], "off": ["300"]})
    assert "경로 일치" not in r2.body


# ── 히트 펼치기 `…/peek/<path>`(이슈 #380 Task 4) ────────────────────────

def test_peek_is_a_fragment_numbered_from_the_first_line(repo):
    """조각이지 페이지가 아니다 — JS 가 히트 줄 아래에 그대로 끼운다. 번호는
    조각의 첫 줄(`lo`)부터다: 1부터면 원본 어디인지 잃는다."""
    path, _ = repo
    _commit(path, "peek", **{"src/P.java": "".join(f"int v{i};\n" for i in range(1, 21))})
    r = codeview.handle("/code/edge/main/peek/src/P.java", {"l": ["10"], "c": ["2"]})
    assert r.code == 200
    assert r.body.startswith('<div class="peek"') and "<!doctype" not in r.body.lower()
    assert "<html" not in r.body.lower() and "<nav" not in r.body.lower()
    assert 'data-first="8"' in r.body and 'data-hit="10"' in r.body
    assert r.body.count('class="l"') == 5                       # 8..12
    assert '<span class="ln">8</span>' in r.body and '<span class="ln">12</span>' in r.body
    assert '<span class="ln">1</span>' not in r.body            # 1부터 다시 매기면 안 된다
    assert "v8" in r.body and "v12" in r.body and "v7" not in r.body


def test_peek_does_not_run_rg_or_git(repo, monkeypatch):
    """파일과 줄을 이미 안다 — 펼치기는 rg 도 git show 도 다시 안 부른다."""
    path, (s1, s2) = repo
    codeview.get_snap("edge", s2)
    _forbid_engine(monkeypatch)
    r = codeview.handle("/code/edge/main/peek/src/A.java", {"l": ["2"]})
    assert r.code == 200 and "getName" in r.body


@pytest.mark.parametrize("p", BAD_PATHS)
def test_peek_rejects_path_outside_snapshot(repo, p, monkeypatch):
    """경로 검증은 `blob` 과 같은 관문을 지난다 — 검증 뒤엔 git·rg 호출이 없다."""
    path, (s1, s2) = repo
    codeview.get_snap("edge", s2)
    _forbid_engine(monkeypatch)
    r = codeview.handle("/code/edge/main/peek/" + p.replace("\0", "%00"), {"l": ["1"]})
    assert r.code == 404, p


def test_peek_clamps_context(repo):
    """`c` 가 아무리 커도 `PEEK_MAX_CONTEXT` 위아래까지다 — 안 그러면 조각 하나가
    파일 전체가 된다."""
    path, _ = repo
    _commit(path, "peekbig", **{"src/Big.java": "".join(f"int v{i};\n" for i in range(1, 301))})
    r = codeview.handle("/code/edge/main/peek/src/Big.java", {"l": ["150"], "c": ["9999"]})
    assert r.code == 200
    assert r.body.count('class="l"') == codeview.PEEK_MAX_CONTEXT * 2 + 1


def test_peek_bad_line_is_404(repo):
    for bad in ({}, {"l": ["abc"]}, {"l": [""]}, {"l": ["0"]}, {"l": ["-4"]}, {"l": ["1.5"]}):
        assert codeview.handle("/code/edge/main/peek/src/A.java", bad).code == 404, bad


def test_peek_bad_context_falls_back_and_clamps_at_file_edges(repo):
    """쓰레기 `c` 에 예외를 던지지 않는다 — 기본 맥락으로 떨어진다. 음수는 0 으로
    죄어 히트 줄 하나만 낸다. 파일(3줄)보다 넓은 구간은 있는 데까지만."""
    for q in ({"l": ["2"], "c": ["abc"]}, {"l": ["2"]}):
        r = codeview.handle("/code/edge/main/peek/src/A.java", q)
        assert r.code == 200, q
        assert 'data-first="1"' in r.body and r.body.count('class="l"') == 3, q
    r = codeview.handle("/code/edge/main/peek/src/A.java", {"l": ["2"], "c": ["-9"]})
    assert r.code == 200 and 'data-first="2"' in r.body and r.body.count('class="l"') == 1


def test_peek_falls_back_to_git_for_files_excluded_from_the_snapshot(repo):
    """스냅샷에서 뺀 확장자는 트리에 실체가 없다 — 그때만 `git show` 로 꺼낸다."""
    path, _ = repo
    _commit(path, "excl", **{"doc/big.pdf": "pdf line one\npdf line two\n"})
    r = codeview.handle("/code/edge/main/peek/doc/big.pdf", {"l": ["1"]})
    assert r.code == 200 and "pdf line one" in r.body


def test_fragment_failure_stays_a_fragment(repo, monkeypatch):
    """조각 요청은 **실패해도 조각**이다(리뷰 I-4).

    `handle()` 이 문서를 통째로 내면 받는 쪽 `template.innerHTML` 이 그걸 삼키고
    `firstElementChild` 가 `<meta>` 를 집어 조용히 빈 스왑이 된다 — `hits` 만
    특례였고 `peek`·`diff?frag=1` 두 조각이 그 밖에 있었다.

    코드는 **뜻대로 남긴다**: 못 찾은 것은 404, 그 밖의 결함은 200(`hits` 와 같다).
    바뀌는 것은 몸통의 모양뿐이다."""
    def boom(*_a, **_k):
        raise RuntimeError("x")

    # 못 찾음 → 404 + 조각
    r = codeview.handle("/code/edge/main/peek/nope.java", {"l": ["1"]})
    assert r.code == 404 and r.body.startswith('<div class="peek"')
    assert "<html" not in r.body.lower() and "<!doctype" not in r.body.lower()
    r = codeview.handle("/code/edge/main/diff/src/A.java",
                        {"frag": ["1"], "a": ["nosuchref9"]})
    assert r.code == 404 and r.body.startswith('<div class="diff-frag"')
    assert "<html" not in r.body.lower() and "<!doctype" not in r.body.lower()

    # 그 밖의 결함 → 200 + 조각
    monkeypatch.setattr(codeview, "render_peek", boom)
    r = codeview.handle("/code/edge/main/peek/src/A.java", {"l": ["2"]})
    assert r.code == 200 and r.body.startswith('<div class="peek"')
    assert "<html" not in r.body.lower()
    monkeypatch.setattr(codeview, "render_diff", boom)
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"frag": ["1"]})
    assert r.code == 200 and r.body.startswith('<div class="diff-frag"')
    assert "<html" not in r.body.lower()


def test_page_failure_is_still_a_whole_page(repo, monkeypatch):
    """반대 방향 — 조각이 **아닌** 요청은 예전대로 문서 한 벌이다. 이걸 같이 재지
    않으면 위 그물은 `handle()` 이 늘 조각을 내도 초록이다."""
    def boom(*_a, **_k):
        raise RuntimeError("y")

    monkeypatch.setattr(codeview, "render_diff", boom)
    r = codeview.handle("/code/edge/main/diff/src/A.java", {})       # frag 없음
    assert r.code == 200 and "<html" in r.body.lower()
    assert '<div class="diff-frag">' not in r.body
    r = codeview.handle("/code/edge/main/blob/nope.java", {})        # 못 찾음
    assert r.code == 404 and "<html" in r.body.lower()


def test_peek_failure_is_visible_instead_of_silent(repo):
    """조각을 못 받았는데 아무 일도 안 일어나면 사용자는 번호가 왜 안 먹는지 못
    읽는다(리뷰 I-4) — 성공이든 실패든 같은 자리에 노드를 끼운다."""
    js = ui.CODE_JS
    tail = js[js.index("/peek/"):]
    assert ".catch(function(){})" not in tail          # 조용히 삼키던 자리
    assert "r.text()" in tail and "r.status" in tail   # 실패 응답의 몸통·코드를 쓴다
    assert tail.count("peekin(") == 2                  # 성공 갈래 1 · 실패 갈래 1
    assert "function peekin(" in js


def test_peek_css_and_js_are_wired(repo):
    """줄 번호(`.hit .ln`)가 손잡이다 — 히트 링크의 기본 이동은 살아 있어야 한다."""
    assert "cursor:pointer" in css_rule(ui.CSS, ".hit .ln")
    # `.peek` 는 달력 팝오버(ui.PEEK_JS)가 이미 쓰는 이름이라 `#hits` 로 좁혀야
    # 그 카드가 안 밀린다 — 맨 `.peek{` 규칙이 다시 생기면 이 단언이 잡는다.
    assert "border-left" in css_rule(ui.CSS, "#hits .peek")
    assert "\n.peek{" not in ui.CSS
    assert "/peek/" in ui.CODE_JS and ".hit .ln" in ui.CODE_JS
    assert "peek" in codeview.ACTIONS


# ── 변경분 스코프 `ch=` + 디렉터리 스코프 링크(이슈 #380 Task 5) ─────────

def test_changed_scope_passes_files_to_grep(repo, monkeypatch):
    """`ch=` 는 rg 의 대상 목록을 바꾼다 — 트리 전체가 아니라 바뀐 파일만."""
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    monkeypatch.setattr(gitlog, "changed_files", lambda *a: ["src/A.java", "notes.txt"])
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert seen["files"] == ["src/A.java", "notes.txt"]


def _snap_holding(monkeypatch, names):
    """스냅샷이 `names` 를 담은 것처럼 보이게 한다 — **목록과 디스크 둘 다**.

    `_changed_scope` 는 목록 멤버십만으로 안 거른다(#390): `.files` 는 커밋 전부를
    담는 정본이라 안 풀린 파일도 들어 있어, rg 가 열 수 있는지는 디스크가 답한다.
    상한·개수를 재는 테스트는 **두 필터를 다 통과할** 파일을 줘야 재려던 것(상한
    판정)을 잰다 — 목록만 채우면 전부 걸러져 상한에 닿지도 못한다."""
    real = codeview.get_snap

    def held(key, sha):
        snap = real(key, sha)
        for n in names:
            path = os.path.join(snap.root, n)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if not os.path.exists(path):        # 진짜 있는 파일을 비우지 않는다
                open(path, "w").close()
        return dataclasses.replace(snap, fileset=frozenset(names))

    monkeypatch.setattr(codeview, "get_snap", held)


def test_changed_scope_over_cap_is_not_applied(repo, monkeypatch):
    """조용히 자르면 '이 파일엔 없다' 는 거짓 결론이 나온다 — 알리고 스코프를 뺀다."""
    names = [f"f{i}.java" for i in range(500)]
    monkeypatch.setattr(gitlog, "changed_files", lambda *a: names)
    _snap_holding(monkeypatch, names)
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert seen.get("files") is None
    assert "500" in r.body and str(codeview.CHANGED_MAX_FILES) in r.body


def test_changed_scope_drops_paths_the_snapshot_does_not_hold(repo, monkeypatch):
    """스냅샷에 없는 경로를 rg argv 에 실으면 **검색 전체가 rc 2 로 죽는다** —
    `changed_files` 는 삭제만 뺀다(`--diff-filter=d`). `CODE_SNAPSHOT_EXCLUDE_DIRS`
    로 통째로 빠진 디렉터리가 그 두 번째 부재의 출처다(#390 실측: edge 의
    `agent-win`, `develop~2` 는 285개 중 17개). 넓은 질의는 rg 를 다 읽기 전에
    끊어 이 버그를 숨기므로, 그물은 **argv 를 직접** 봐야 한다."""
    monkeypatch.setattr(gitlog, "changed_files",
                        lambda *a: ["src/A.java", "gone/Excluded.java"])
    _snap_holding(monkeypatch, ["src/A.java"])
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert seen.get("files") == ["src/A.java"]
    # 뺐다고 말해야 한다 — 안 말하면 "바뀐 2개에서 찾았다" 가 실제로 훑은 1개를
    # 덮어, 안 훑은 자리를 두고 '없다' 로 읽게 만든다.
    assert "1개는 이 스냅샷에 없어 뺐다" in r.body


def test_changed_scope_drops_paths_the_manifest_lists_but_disk_does_not_hold(repo, monkeypatch):
    """목록(`.files`)엔 있고 **디스크엔 없는** 파일도 빠져야 한다.

    앞 그물과 다른 갈래다: 저기선 목록 자체에 없었지만, 여기선 목록에 **있다**.
    `.files` 는 커밋 전부를 담는 정본이라(미리보기가 그 목록으로 "이 커밋의
    파일인가" 를 판정한다) 제외된 파일이 그대로 올라 있고, 그 경로를 rg argv 에
    실으면 rc 2 로 검색 전체가 죽는다(실측 2026-09-07 게이트 [24]:
    `rg: agent-win/…/base.json: IO error … No such file`).

    `img/x.png` 를 쓰는 이유: `CODE_SNAPSHOT_EXCLUDE` 의 확장자라 **진짜로**
    목록엔 있고 디스크엔 없다 — fileset 을 가짜로 세우지 않아 그물이 실물을 잰다."""
    _path, (_s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    # 전제부터 잰다 — 이 둘이 깨지면 아래 단언은 아무것도 안 재고 초록이 된다.
    assert "img/x.png" in snap.fileset
    assert not os.path.exists(os.path.join(snap.root, "img/x.png"))

    monkeypatch.setattr(gitlog, "changed_files",
                        lambda *a: ["src/A.java", "img/x.png"])
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert seen.get("files") == ["src/A.java"]
    assert "1개는 이 스냅샷에 없어 뺐다" in r.body


def test_changed_scope_drops_a_symlink_that_leaves_the_snapshot(repo, monkeypatch, tmp_path):
    """스냅샷 **밖**을 가리키는 심링크는 rg argv 에 실리면 안 된다.

    `os.path.exists` 는 심링크를 따라가고 rg 도 명시 인자로 준 심링크는 따라간다
    — 그대로 두면 변경분 검색이 스냅샷이 아니라 **현재 살아 있는 트리**를 훑고,
    그 히트의 blob 링크는 `.files` 밖이라 열리지도 않는다(독립 리뷰 I-2 실측:
    claude-home 의 추적 심링크 22개 중 몇이 다른 저장소를 절대경로로 가리킨다).

    안쪽을 가리키는 심링크는 **남아야 한다** — 그건 스냅샷이 담은 파일이다.
    양쪽을 한 그물에서 재야 봉쇄가 과녁을 넘겼는지까지 보인다."""
    _path, (_s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    outside = tmp_path / "outside.java"
    outside.write_text("class Outside { int getName() { return 9; } }\n")
    os.symlink(outside, os.path.join(snap.root, "escape.java"))          # 밖을 가리킨다
    os.symlink(os.path.join(snap.root, "src", "A.java"),
               os.path.join(snap.root, "inside.java"))                   # 안을 가리킨다
    assert os.path.exists(os.path.join(snap.root, "escape.java"))        # 전제: exists 는 통과시킨다

    monkeypatch.setattr(gitlog, "changed_files",
                        lambda *a: ["src/A.java", "escape.java", "inside.java"])
    monkeypatch.setattr(codeview, "get_snap",
                        lambda k, s: dataclasses.replace(
                            snap, fileset=frozenset(["src/A.java", "escape.java", "inside.java"])))
    seen = {}
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: seen.update(kw) or codecache.GrepResult([], False))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert seen.get("files") == ["src/A.java", "inside.java"]


def test_changed_scope_all_missing_is_not_the_same_as_nothing_changed(repo, monkeypatch):
    """전부 스냅샷 밖인 것과 '바뀐 파일이 0건' 은 **다른 말**이다. 같은 문구로
    뭉개면 '그 디렉터리엔 없다' 는 거짓 결론을 준다."""
    monkeypatch.setattr(gitlog, "changed_files", lambda *a: ["gone/A.java", "gone/B.java"])
    _snap_holding(monkeypatch, [])
    calls = []
    monkeypatch.setattr(codecache, "grep",
                        lambda s, q, **kw: calls.append(kw) or codecache.GrepResult([], False))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert calls == []                      # 훑을 게 없으면 rg 는 0회다
    assert "모두 이 스냅샷 밖이다" in r.body
    assert "바뀐 파일이 없다" not in r.body


def test_changed_scope_zero_files_skips_rg(repo, monkeypatch):
    """바뀐 파일이 0건이면 답은 이미 나왔다 — rg 를 **0회** 돌리고 그렇다고 말한다."""
    monkeypatch.setattr(gitlog, "changed_files", lambda *a: [])
    called = []
    monkeypatch.setattr(codecache, "grep", lambda *a, **k: called.append(1))
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"], "ch": ["main"]})
    assert r.code == 200
    assert called == []
    assert "바뀐 파일이 없다" in r.body


def test_changed_scope_never_lets_an_option_reach_git(repo, tmp_path, monkeypatch):
    """`ch` 는 git argv **한 칸**(`base...ref`)에 들어간다 — 검증 없이 넘기면
    `git diff --name-only --diff-filter=d '--output=<경로>...HEAD'` 가 rc 0 으로
    **그 경로에 파일을 만든다**(컨트롤러 실측 2026-09-07). 규칙 밖 값은
    `_single_ref` 에서 걸려 git 이 아예 안 돈다.

    `changed_files` 를 가로막지 않고 **엿보기만** 한다 — 막아 버리면 검증을
    지우는 변이가 파일을 못 만들어 그물이 헐거워진다."""
    probe = tmp_path / "injected.txt"
    real_changed = gitlog.changed_files
    calls = []

    def spy_changed(repo_path, base, ref):
        calls.append((base, ref))
        return real_changed(repo_path, base, ref)

    real_run = gitlog._run
    ran = []

    def spy_run(repo_path, *args):
        ran.append(args)
        return real_run(repo_path, *args)

    monkeypatch.setattr(gitlog, "changed_files", spy_changed)
    monkeypatch.setattr(gitlog, "_run", spy_run)
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["getName"], "ch": [f"--output={probe}"]})
    assert r.code == 200
    assert calls == [], f"검증 없이 git 으로 갔다: {calls}"
    assert not any("diff" in a for a in ran), f"git diff 가 돌았다: {ran}"
    assert not any(str(probe) in " ".join(a) for a in ran), ran
    assert not probe.exists()
    assert list(tmp_path.glob("injected*")) == [], "파일이 생겼다 — 임의 파일 쓰기다"


def test_tree_and_blob_have_a_search_here_link(repo):
    """디렉터리 스코프는 새 파라미터를 만들지 않는다 — 기존 좁힘 칸(`g`)을 채운다."""
    t = codeview.handle("/code/edge/main/tree/src", {})
    assert t.code == 200
    assert "여기서 검색" in t.body
    assert "g=%2Fsrc%2F%2A%2A" in t.body
    b = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert b.code == 200
    assert "이 폴더 검색" in b.body and "g=%2Fsrc%2F%2A%2A" in b.body       # 파일 머리는 19회차에 「이 폴더 검색」
    root = codeview.handle("/code/edge/main/tree", {})
    assert root.code == 200 and "g=%2A%2A" in root.body


# ── 결과 사이 이동 + 최근 검색(이슈 #380 Task 7) ───────────────────────────

def test_hits_are_rows_for_jk(repo):
    """새 키를 만들지 않는다 — 이미 등재된 `j`/`k`(행 이동)가 히트를 짚게 한다.

    `hotkeys.HK_RE` 가 `^[a-fh-z0-9,.;]$` 라 대문자는 애초에 못 받는다. `KEYS_JS` 의
    행 수집자가 `a.row` 를 잡고 `linkOf` 가 앵커 자신을 링크로 받으므로, 히트에
    `row` 를 붙이는 것만으로 JS 한 줄도 안 고치고 이동이 붙는다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["getName"]})
    assert r.code == 200 and 'class="hit row"' in r.body
    assert "a.row" in ui.KBDBASE_JS   # 행 수집자(ROWSEL)는 늘 실리는 키 바탕으로 옮겼다(#2345 판단 28) — keys.js 는 _kb0 로 받는다


def test_hit_row_cancels_the_row_border(repo):
    """`.row` 의 `border-top` 은 히트에 얹히면 안 된다 — 한 장 300줄이면 가로줄
    300개다(실측: `.hit` 이 display·padding·color 는 덮지만 테두리는 안 덮는다).
    `scroll-margin` 은 반대로 물려받아야 한다 — `j`/`k` 가 고정 머리 아래로
    `scrollIntoView` 할 때 쓰는 몫이다."""
    assert "border-top:0" in css_rule(ui.CSS, "#hits .hit.row")
    assert "scroll-margin" in css_rule(ui.CSS, ".row")


def test_empty_query_page_shows_recent_queries(repo):
    """빈 질의 화면은 지난 질의를 되돌려준다 — 손잡이까지 실은 링크로."""
    search.touch_query("edge", "main", "getName", {})
    r = codeview.handle("/code/edge/main", {})
    assert r.code == 200
    assert "최근 검색" in r.body and "getName" in r.body


def test_recent_query_link_restores_opts(repo):
    """링크가 손잡이를 안 실으면 다시 친 질의가 다른 결과를 낸다 — 장 이동
    (`_page_nav`)과 같은 매핑이라야 둘이 어긋나지 않는다."""
    search.touch_query("edge", "main", "getName", {"case": "i", "word": True})
    r = codeview.handle("/code/edge/main", {})
    assert "?q=getName&amp;c=i&amp;w=1" in r.body
    assert "c=i" in r.body and "w=1" in r.body


def test_only_the_first_page_is_recorded(repo):
    """장을 넘길 때마다 같은 질의를 다시 적으면 표가 장 수만큼 부풀고, 다른
    질의를 상한 밖으로 밀어낸다."""
    codeview.handle("/code/edge/main/hits", {"q": ["getName"], "off": ["300"]})
    assert search.recent_queries() == []
    codeview.handle("/code/edge/main/hits", {"q": ["getName"]})
    assert [x["q"] for x in search.recent_queries()] == ["getName"]


# ── 심볼 정의 카드 + 사용처 모두(이슈 #380 Task 8) ─────────────────────────

@pytest.fixture
def symsnap(repo):
    """심볼 색인이 든 스냅샷. 색인은 `codecache.snapshot` 이 스냅샷 트랜잭션
    안에서 만든다(`symbols.build`) — 손으로 `.symbols` 를 쓰면 그 형식이 진짜
    색인과 어긋나도 그물이 초록이다."""
    path, _ = repo
    _commit(path, "[#380] 심볼", **{
        "src/ClusterSseEmitterService.java":
            "package a;\npublic class ClusterSseEmitterService {\n"
            "    public void send() {}\n}\n",
        "src/ClusterNode.java": "package a;\npublic class ClusterNode {\n}\n",
        # 같은 이름 정의 6개 — 상한(5)보다 하나 많아야 자르기가 그물에 걸린다.
        "tools/dup.py": "def dup():\n    pass\n" * 6})
    return codeview.get_snap("edge", _g(path, "rev-parse", "HEAD"))


def test_defs_card_on_exact_symbol_match(symsnap):
    h = codeview._defs_card("edge", "main", symsnap, "ClusterSseEmitterService")
    assert "정의" in h
    assert "blob/" in h
    assert "src/ClusterSseEmitterService.java" in h


def test_defs_card_is_case_insensitive_exact(symsnap):
    assert codeview._defs_card("edge", "main", symsnap, "clusterSSEemitterservice") != ""


def test_defs_card_absent_on_partial_match(symsnap):
    """부분 일치로는 안 낸다 — 흔한 낱말마다 카드가 뜨면 소음이다."""
    assert codeview._defs_card("edge", "main", symsnap, "Cluster") == ""


def test_defs_card_absent_without_index(symsnap):
    """옛 스냅샷(`symbols=None`)은 조용히 건너뛴다 — 예외도 빈 카드도 아니다."""
    import dataclasses
    old = dataclasses.replace(symsnap, symbols=None)
    assert codeview._defs_card("edge", "main", old, "ClusterSseEmitterService") == ""


def test_defs_card_has_usages_link_with_word_flag(symsnap):
    """정의와 사용처를 가르는 것은 색인이 아니라 `w=1` 재질의 한 번이다."""
    h = codeview._defs_card("edge", "main", symsnap, "ClusterSseEmitterService")
    assert "w=1" in h and "사용처" in h


def test_defs_card_capped(symsnap):
    """정의가 상한보다 많아도 카드는 `DEFS_MAX` 줄에서 끊는다."""
    h = codeview._defs_card("edge", "main", symsnap, "dup")
    assert h.count('class="row"') == codeview.DEFS_MAX


def test_defs_card_rides_above_the_path_fold_in_hits(symsnap):
    """카드가 함수로만 있고 절에 안 붙으면 화면에는 없다 — 경로 일치보다 위다."""
    r = codeview.handle("/code/edge/main", {"q": ["ClusterSseEmitterService"]})
    assert r.code == 200 and "정의" in r.body
    assert r.body.index("정의") < r.body.index("경로 일치")


# ── 뷰어 연속성 — 찾기 손잡이 · n/N · 검색어 강조(이슈 #380 Task 10) ────────
#
# 계획서는 `_find_lines(text, needle, *, case, word) -> set[int]` 를 적었지만
# 실물은 `_find_lines(lines, src, find) -> (남은 줄, 안내)` 다 — *이미 그려진*
# 줄을 거르고 `FIND_MAX_LINES` 상한과 "N줄 중 M줄 일치" 안내를 함께 낸다.
# 통째로 갈면 상한과 안내가 사라지므로 모양은 그대로 두고 손잡이 둘만 얹는다.

def _lines_of(text):
    """(줄 HTML, 원문 줄) — `code_lines` 와 **같은 셈**이라야 필터 인덱스가 맞는다."""
    src = codeview._src_lines(text)
    return ([f'<div class="l" id="L{i}"><span class="ln">{i}</span>{s}</div>'
             for i, s in enumerate(src, 1)], src)


def _blob_find(find, **kw):
    """`?f=` 갈래 본문 — 손잡이는 URL 파라미터로만 준다(JS 없이 서버가 읽는다)."""
    q = {"f": [find]}
    q.update({k: [v] for k, v in kw.items()})
    return codeview.handle("/code/edge/main/blob/src/A.java", q).body


class _NoRe:
    """`codeview.re` 자리에 끼우는 허수아비 — 어떤 이름을 꺼내도 실패한다.

    계획서는 `codeview.re.compile` 을 갈아 끼웠는데 그건 **전역 `re` 모듈**의
    속성이라 같은 테스트 안에서 도는 다른 코드(pygments·ui·pytest 자신)의 정규식
    까지 함께 죽는다 — 거짓 실패도, 엉뚱한 곳에서 나는 통과도 만든다. 이름
    하나(`codeview.re`)만 되꽂으면 범위가 이 모듈로 닫힌다. `compile` 만이 아니라
    `search`·`escape` 같은 모듈 함수도 안에서 컴파일하므로 속성 전부를 막는다."""

    def __getattr__(self, name):
        pytest.fail(f"사용자 입력이 re.{name} 로 갔다")


def test_find_lines_case_knob():
    """기본은 대소문자 무시, `case=True` 면 구분 — 모양(남은 줄·안내)은 그대로다."""
    lines, src = _lines_of("Alpha\nalpha\nALPHA\n")
    kept, note = codeview._find_lines(lines, src, "alpha")
    assert kept == lines and "3줄 중 3줄" in note
    kept, note = codeview._find_lines(lines, src, "alpha", case=True)
    assert kept == [lines[1]] and "3줄 중 1줄" in note


def test_find_lines_word_knob():
    """`word=True` 는 매치 양옆이 낱말 글자가 아닌 자리만 센다."""
    lines, src = _lines_of("value\nvalues\nmy_value\nvalue.x\n")
    kept, _ = codeview._find_lines(lines, src, "value", word=True)
    assert kept == [lines[0], lines[3]]
    kept, _ = codeview._find_lines(lines, src, "value")
    assert kept == lines                       # 손잡이 없이는 넷 다


def test_find_lines_caps_and_notes():
    """상한(`FIND_MAX_LINES`)과 안내는 손잡이를 얹어도 살아 있어야 한다."""
    lines, src = _lines_of("hit\n" * (codeview.FIND_MAX_LINES + 7))
    kept, note = codeview._find_lines(lines, src, "hit", word=True)
    assert len(kept) == codeview.FIND_MAX_LINES
    assert f"{codeview.FIND_MAX_LINES}줄까지" in note and "줄 일치" in note


def test_find_never_compiles_user_regex(monkeypatch):
    """사용자 질의를 파이썬 `re` 에 안 넣는다는 기존 결정을 손잡이가 깨지 않는다."""
    monkeypatch.setattr(codeview, "re", _NoRe())
    lines, src = _lines_of("a(b\n")
    for kw in ({}, {"word": True}, {"case": True}, {"case": True, "word": True}):
        assert codeview._find_lines(lines, src, "a(b", **kw)[0] == lines


def test_blob_find_bar_has_case_and_word_knobs(repo):
    """손잡이는 GET 폼 안에 산다 — JS 없이도 같은 칸에서 서버로 간다."""
    b = _blob_find("Name")
    assert 'id="findcase" name="fc" value="1"' in b
    assert 'id="findword" name="fw" value="1"' in b
    assert 'id="findcase" name="fc" value="1" checked' not in b
    b = _blob_find("Name", fc="1", fw="1")
    assert 'id="findcase" name="fc" value="1" checked' in b
    assert 'id="findword" name="fw" value="1" checked' in b


def test_blob_find_knobs_narrow_the_server_filter(repo):
    """`fc`·`fw` 가 서버 필터까지 닿는다 — 안 닿으면 눌러도 같은 줄이 남는다."""
    assert "3줄 중 1줄" in _blob_find("name")
    assert "3줄 중 0줄" in _blob_find("name", fc="1")
    assert "3줄 중 1줄" in _blob_find("Name", fc="1")
    assert "3줄 중 1줄" in _blob_find("getName", fw="1")
    assert "3줄 중 0줄" in _blob_find("Name", fw="1")      # getName 안이라 경계가 아니다


def test_blob_marks_the_query_that_brought_the_reader(repo):
    """검색에서 온 `q` 를 뷰어에서도 짚는다.

    이름은 먼저 grep 했다 — `data-hit` 은 펼치기 조각(`render_peek`)이 이미 쓰고
    `--hit-bg` 는 이 저장소에 없다. 그래서 `data-qhit` + 기존 `--warn-bg` 다."""
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"q": ["getName"]})
    assert r.code == 200
    assert 'id="L2" data-qhit="1"' in r.body
    assert 'id="L1" data-qhit="1"' not in r.body
    assert "var(--warn-bg)" in css_rule(ui.CSS, ".code .l[data-qhit]")
    # `q` 가 없으면 어느 줄에도 안 붙는다 — CSS·JS 가 실어 나르는 셀렉터 글자
    # (`[data-qhit]`)와 헷갈리지 않게 속성 **값**까지 보고 센다.
    plain = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert 'data-qhit="1"' not in plain.body


def test_blob_marks_query_characters_in_plain_branch(repo, monkeypatch):
    """하이라이트 갈래는 토큰 span 위에 `<mark>` 를 못 얹으니 줄 배경으로 말하고,
    평문 갈래에서만 글자를 감싼다."""
    monkeypatch.setattr(codeview, "CODE_HL_MAX_LINES", 0)
    b = codeview.handle("/code/edge/main/blob/src/A.java", {"q": ["getName"]}).body
    assert "<mark>getName</mark>" in b and 'id="L2" data-qhit="1"' in b


def test_blob_js_walks_matches_with_n(repo):
    """`n`/`N` 은 등재가 아니라 `BLOB_JS` 안에서 푼다.

    `n` 은 이미 전역 층의 키다(`ui.KEYS_JS` 의 새 이슈 분기) 그리고
    `hotkeys.factory()` 는 `g` 접두 **화면 이동** 글자표라 여기에 `n` 을 넣는 건
    범주 오류다 — 실제로 `/inbox` 가 그 글자를 이미 쓴다. 대신 `BLOB_JS` 가
    페이지에 **먼저** 실려(같은 document 리스너에서 앞선다) 걸린 줄이 있을 때만
    먹고 `preventDefault` + `stopImmediatePropagation` 로 전역 분기를 접는다."""
    src = ui.BLOB_JS
    # 글자는 물리 자리(kbdbase ch)로 읽고 N 은 Shift 로 가른다(이슈 #20292 가6 — 한글 자판의 ㅜ 도 n)
    assert "if(kc!=='n')return;" in src and "step(e.shiftKey?-1:1);" in src
    assert "stopImmediatePropagation" in src
    assert "data-qhit" in src
    assert "if(e.repeat||!marks().length)return;" in src   # 걸린 줄이 없으면(그리고 반복이면) 키를 흘린다
    assert "location.hash=" not in src.split("function step(dir)")[1].split("document.addEventListener")[0]   # 조각 이동은 포커스·스크롤을 망친다(4차 실측)
    b = inline_assets(codeview.handle("/code/edge/main/blob/src/A.java", {}).body)
    assert b.index("stopImmediatePropagation") < b.index("window._hk")
    assert ui.HOTKEY_DEFAULTS["/inbox"] == "n"        # 등재표는 이미 이 글자를 썼다


def test_hotkeys_rejects_uppercase_still(repo):
    """`HK_RE` 를 넓히지 않았다 — `N` 은 등재가 아니라 `n` 의 짝으로 JS 가 파생한다.

    **앞 두 줄은 가드다(이 판의 커버리지가 아니다).** `hotkeys.py` 는 이 브랜치에서
    0줄 바뀌었고 그 둘은 머지 기준점에서도 그대로 통과한다 — 남겨 두는 뜻은 하나,
    `N` 을 등재표로 밀어 넣는 후속 수정을 막는 것이다(리뷰 I-7).

    이 판이 실제로 지키는 것은 뒤 두 줄이다: 짝은 **화면에 실린 스크립트**가
    파생하므로, 그 파생이 사라지면 여기가 빨개진다."""
    assert not hotkeys.HK_RE.match("N")                     # 가드
    assert "N" not in hotkeys.factory().values()            # 가드
    b = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    assert 'data-hk="N"' not in b                           # 등재로 새지 않았다
    assert "if(kc!=='n')return;" in b and "step(e.shiftKey?-1:1);" in b   # 파생(Shift 가 이전)은 실린 스크립트 안에 있다(#20292 — 물리 자리로 읽는다)


# ── blame 띠에서 그 자리 diff 펼치기(이슈 #380 Task 11) ──────────────────────

def test_diff_frag_returns_fragment_only(hist):
    """`frag=1` 은 같은 계산을 포장만 바꿔 낸다 — 문서 골격도 폼도 안 싣는다.

    조각이 문서면 blame 이 `<div>` 안에 `<html>` 을 끼운다(`template.innerHTML`
    이 문서를 먹고 `firstElementChild` 가 엉뚱한 것을 집는 자리 — `/hits` 가
    이미 겪었다)."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle(f"/code/edge/{s3}/diff/src/A.java",
                        {"a": [f"{s3}^"], "b": [s3], "frag": ["1"]})     # 띠가 내는 그 꼴
    assert r.code == 200
    assert r.body.startswith('<div class="diff-frag">')
    assert "<html" not in r.body.lower() and "<!doctype" not in r.body.lower()
    assert "<nav" not in r.body.lower()
    assert "codebar" not in r.body and 'name="a"' not in r.body      # 폼은 부르는 화면에 이미 있다
    assert "removeLocal" in r.body and 'class="l a"' in r.body       # 계산은 페이지 갈래와 같다


def test_diff_page_unchanged_without_frag(hist):
    """`frag` 없이는 지금까지의 페이지 그대로다 — 조각은 덧붙인 갈래일 뿐이다."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle(f"/code/edge/{s3}/diff/src/A.java", {"a": [f"{s3}^"], "b": [s3]})
    assert r.code == 200 and "<html" in r.body.lower()
    assert "codebar" in r.body and 'name="a"' in r.body
    # 글자 `diff-frag` 자체는 CSS 가 온 페이지에 실어 나른다 — 마크업으로 나왔는지를 본다
    assert '<div class="diff-frag">' not in r.body


def test_diff_frag_alert_path_is_also_a_fragment(hist):
    """출구가 **둘**이다 — '직전 커밋이 없다' 갈래도 조각이어야 한다. 한쪽만
    감싸면 그 갈래만 문서를 통째로 내고, 받는 쪽은 그것을 `<div>` 안에 넣는다."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle(f"/code/edge/{s1}/diff/src/A.java", {"frag": ["1"]})   # s1 이 이 경로의 첫 커밋
    assert r.code == 200 and "직전 커밋이 없다" in r.body
    assert r.body.startswith('<div class="diff-frag">')
    assert "<html" not in r.body.lower() and "<!doctype" not in r.body.lower()
    assert "codebar" not in r.body and 'name="a"' not in r.body


def test_blame_band_carries_frag_target_and_keeps_href(hist):
    """띠는 **진짜 링크로 남는다** — 스크립트가 죽어도 그 주소로 이동한다.
    `data-diff` 는 같은 목적지의 조각판(`frag=1`)이고, 띠마다 하나씩 붙는다."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {})
    page = codeview.url("edge", "main", "diff", "src/A2.java", a=f"{s3}^", b=s3)
    frag = codeview.url("edge", "main", "diff", "src/A2.java", a=f"{s3}^", b=s3, frag="1")
    assert f'href="{ui.esc(page)}"' in r.body
    assert f'data-diff="{ui.esc(frag)}"' in r.body
    assert r.body.count('data-diff="') == r.body.count('<a class="bl"') == 4


def test_diff_frag_still_rejects_empty_path(hist, monkeypatch):
    """빈 경로면 pathspec 이 저장소 전체로 퍼진다 — 조각 갈래에서도 그대로 막는다."""
    path, (s1, s2, s3, s4) = hist
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    assert codeview.handle("/code/edge/main/diff", {"frag": ["1"]}).code == 404
    assert codeview.handle("/code/edge/main/diff/", {"frag": ["1"], "a": [s1], "b": [s2]}).code == 404
    assert not any(a and a[0] == "diff" for a in argv)      # git diff 는 한 번도 안 돌았다


def test_blame_page_ships_the_band_click_script(hist):
    """위임 클릭은 blame 화면에만 싣는다(`BLOB_JS` 와 같은 자리) — 온 사이트
    스크립트로 올리면 `ui.page` 를 지나는 모든 화면이 그 글자를 나른다."""
    r = codeview.handle("/code/edge/main/blame/src/A2.java", {})
    assert ui.BLAME_JS in r.body
    assert ui.BLAME_JS not in ui.page("x", "")             # 전역 층엔 안 실린다
    js = ui.BLAME_JS
    assert "data-diff" in js and "preventDefault" in js
    assert "diff-frag" in js                                # 두 번째 누름은 접는다
    assert "getAttribute('href')" in js                     # fetch 가 실패하면 그 주소로 간다
    # 새 이름은 조상으로 좁힌다 — 조각은 `.code` 안에 들어가므로 맨 선택자면
    # 어느 화면의 어떤 diff 에도 붙는다.
    assert "\n.diff-frag{" not in ui.CSS
    assert "border-left" in css_rule(ui.CSS, ".blame .diff-frag")


def test_live_diff_fragment_passes_through_the_route(hist):
    """조각은 브라우저의 `fetch` 로 온다 — `handle()` 을 직접 부르는 테스트는
    `do_GET` 의 쿼리 전달을 한 줄도 안 지난다(helpers.LiveConsole docstring).
    `frag` 가 그 길에서 떨어지면 페이지 한 벌이 `<div>` 안으로 들어간다."""
    path, (s1, s2, s3, s4) = hist
    codeview.get_snap("edge", s3)
    codeview.get_snap("edge", _g(path, "rev-parse", "HEAD"))
    with LiveConsole() as c:
        code, body = c.get(f"/code/edge/{s3}/diff/src/A.java?a={s3}%5E&b={s3}&frag=1")
        assert code == 200 and body.startswith('<div class="diff-frag">')
        assert "<html" not in body.lower() and "codebar" not in body
        assert c.get("/code/edge/main/diff/?frag=1")[0] == 404      # 빈 경로는 이 길에서도 404


# ── diff 좌우 보기·낱말 강조·맥락 늘리기(이슈 #380 Task 12) ──────────────

def _diff_argv(monkeypatch):
    """`git` 호출 인자를 모으는 스파이 — 진짜 git 은 그대로 돈다."""
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    return argv


def test_tests_exercise_this_branchs_diff_report():
    """그물은 브랜치 사본의 `diff_report` 를 봐야 한다 — 옛 홈 자리의 사본(옛 시그니처)을 재면
    거짓 RED/거짓 GREEN 이 난다. `DIFF_REPORT_DIR` 은 관제소 트리 안 `diff-report/` 다(이슈 #1052)."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    got = os.path.abspath(codeview.dr.__file__)
    assert got.startswith(here + os.sep), got


def test_diff_context_param_passed_to_git(hist, monkeypatch):
    path, (s1, s2, s3, s4) = hist
    argv = _diff_argv(monkeypatch)
    r = codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3], "u": ["20"]})
    assert r.code == 200
    assert any("-U20" in a for a in argv)


def test_diff_context_full(hist, monkeypatch):
    path, (s1, s2, s3, s4) = hist
    argv = _diff_argv(monkeypatch)
    codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3], "u": ["full"]})
    assert any(f"-U{codeview.DIFF_CONTEXT_FULL}" in a for a in argv)


def test_diff_context_clamped(hist, monkeypatch):
    """범위 밖은 400 이 아니라 조인다 — 손잡이를 만지다 화면이 죽으면 안 된다."""
    path, (s1, s2, s3, s4) = hist
    argv = _diff_argv(monkeypatch)
    codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3], "u": ["9999"]})
    codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3], "u": ["-5"]})
    codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3], "u": ["몰라"]})
    assert any(f"-U{codeview.DIFF_CONTEXT_MAX}" in a for a in argv)     # 9999 → 상한
    assert any("-U0" in a for a in argv)                                # 음수 → 0
    assert any("-U3" in a for a in argv)                                # 형식 밖 → 기본 3


def test_diff_side_toggle_and_form(hist):
    """`side=1` 이면 좌우 두 칸 · 폼엔 좌우 토글과 맥락 셀렉터가 있다."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3], "side": ["1"]})
    assert r.code == 200 and 'class="diff side"' in r.body
    assert 'class="dl"' in r.body and 'class="dr"' in r.body
    r2 = codeview.handle("/code/edge/main/diff/src/A2.java", {"a": [s3]})
    assert 'class="diff"' in r2.body and 'class="dl"' not in r2.body
    assert 'name="side"' in r2.body and 'name="u"' in r2.body            # 폼 손잡이 둘


def test_diff_marks_changed_words_in_paired_lines(hist):
    """한 줄이 한 줄로 바뀌면 바뀐 낱말만 마크한다 — 짝이 안 맞으면 안 한다."""
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"a": [s1], "b": [s2]})
    assert r.code == 200 and "<mark>1</mark>" in r.body and "<mark>2</mark>" in r.body
    assert "<mark>getName</mark>" not in r.body
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"a": [s2], "b": [s3]})
    assert r.code == 200 and "<mark>" not in r.body                     # 1 대 3 — 짝이 없다


# ── Task 16: `.xml` 뷰어의 화면 미리보기 버튼(이슈 #380 배치 B) ──────────────
#
# 지키는 것 셋.
# ① 한 번 렌더가 **16.4MB / 112요청**이다(spec B2 실측) — 그래서 iframe 은 누르기
#    전에 붙어 있으면 안 된다. 버튼만 있고 iframe 은 0개인 상태가 계약이다.
# ② `xmlns:w2=` 가 없는 xml 은 화면이 아니다 — 판정은 `symbols._SCREEN_FILE` 과
#    같은 한 벌이다(두 자리가 갈리면 색인과 뷰어가 다른 것을 화면이라 부른다).
# ③ 호스트를 **박지 않는다**. 브라우저가 온 이름을 그대로 쓰고 포트만 가른다 —
#    포트가 갈리는 것이 격리의 유일한 근거인데(같은 오리진 대조군은 `parent.document`
#    ·`localStorage` 가 전부 뚫렸다, spec B1) 호스트를 박으면 브라우저가 다른
#    이름으로 온 순간 미리보기가 통째로 죽거나 의도와 다른 오리진을 문다.
DOCROOT = config.PREVIEW_DOC_ROOT
SCREEN_XML = ('<?xml version="1.0" encoding="UTF-8"?>\n'
              '<html xmlns:w2="http://www.inswave.com/websquare">\n'
              '<head><title>감사로그</title></head><body><w2:textbox id="t"/></body></html>\n')


@pytest.fixture
def screenrepo(repo):
    """doc root 안 화면 xml 하나 · doc root 안 비화면 xml 하나 · doc root 밖 xml 하나.

    비화면 xml 을 **doc root 안에** 두는 것이 요점이다 — 계획서의 예(`pom.xml`)는
    doc root 밖이라 `xmlns:w2=` 검사를 지워도 여전히 버튼이 안 난다(변이가 안 걸린다).
    두 자리를 다 두어야 그물이 검사 둘을 따로 잰다."""
    path, _ = repo
    sha = _commit(path, "[#380] 화면 xml 픽스처", **{
        f"{DOCROOT}/setting/auditLog.xml": SCREEN_XML,
        f"{DOCROOT}/setting/beans.xml": "<beans><bean id='a' class='A'/></beans>\n",
        "webapp-manager/pom.xml": "<project><artifactId>webapp-manager</artifactId></project>\n"})
    _unpack()
    return path, sha


def test_xml_blob_has_preview_button(screenrepo):
    _path, sha = screenrepo
    r = codeview.handle(f"/code/edge/main/blob/{DOCROOT}/setting/auditLog.xml", {})
    assert r.code == 200
    assert "화면 미리보기" in r.body
    assert ":8100/p/edge/" in r.body
    # 호스트가 안 박혔다 — 값은 `:포트/경로` 로 시작하고 앞은 브라우저가 채운다.
    assert f'data-src=":{config.PREVIEW_PORT}/p/edge/{sha}/' in r.body
    # 호스트 문서는 **저장소 파일이 아니다** — 미리보기 서버가 이 주소에 지어 낸다.
    assert "websquare/__preview_host__.html" in r.body
    assert "w2xPath=%2Fsetting%2FauditLog.xml" in r.body


def test_preview_button_does_not_point_at_the_app_shell(screenrepo):
    """`websquare/websquare.html` 은 화면 호스트가 아니라 **앱 셸**이다(실측
    2026-09-07): `<body>` 가 비어 있고 `../../api/site/brand/bootstrap.js` 라는
    백엔드 API 를 동기로 부른다 — 미리보기 서버엔 그 API 가 없고 CSP 의
    `connect-src 'none'` 이 XHR 도 닫는다. `w2xPath` 를 읽는 것은
    `websquare/devicePreview.html` 쪽이고, 그마저 결국 같은 셸로 iframe 을 건다."""
    _path, _sha = screenrepo
    r = codeview.handle(f"/code/edge/main/blob/{DOCROOT}/setting/auditLog.xml", {})
    src = re.search(r'data-src="([^"]+)"', r.body).group(1)
    assert src.endswith("/websquare/__preview_host__.html"
                        "?w2xPath=%2Fsetting%2FauditLog.xml"), src
    assert "websquare.html" not in src, src
    assert "devicePreview" not in src, src


def test_xml_preview_is_not_auto_rendered(screenrepo):
    """1회 16.4MB / 112 요청이다 — 누를 때만 붙는다."""
    r = codeview.handle(f"/code/edge/main/blob/{DOCROOT}/setting/auditLog.xml", {})
    assert r.code == 200
    assert "화면 미리보기" in r.body        # 버튼은 있고
    assert "<iframe" not in r.body          # 붙어 있진 않다


def test_preview_card_says_the_data_never_arrives(screenrepo):
    """카드가 전송량만 말하면, 틀 안에서 앱이 띄우는 빨간 토스트가 "미리보기가
    고장 났다"로 읽힌다(이슈 #390 보정 3, 라이브 실측). 앱의 조회는 미리보기
    서버로 가고 그쪽은 저장소 파일만 낸다 — 설계대로라고 화면이 말해야 한다."""
    r = codeview.handle(f"/code/edge/main/blob/{DOCROOT}/setting/auditLog.xml", {})
    assert "틀만 그린다" in r.body and "데이터는 안 온다" in r.body
    assert "The request failed with a server error." in r.body
    assert "고장이 아니라" in r.body


def test_non_websquare_xml_has_no_button(screenrepo):
    """xmlns:w2 가 없는 xml 은 화면이 아니다 — doc root 안팎 둘 다 잰다."""
    for p in (f"{DOCROOT}/setting/beans.xml", "webapp-manager/pom.xml"):
        r = codeview.handle(f"/code/edge/main/blob/{p}", {})
        assert r.code == 200, p
        assert "화면 미리보기" not in r.body, p
        assert f":{config.PREVIEW_PORT}/p/" not in r.body, p


def test_preview_button_ships_its_script_and_a_height_rule(screenrepo):
    """iframe 은 JS 가 만든다 — 그 조각과 높이 규칙이 이 페이지에 실려야 한다.

    높이 규칙이 없으면 iframe 은 브라우저 기본값 150px 로 접힌다(`.htmlprev` 와
    같은 함정). 조각은 **이 화면에서만** 싣는다 — 전역 층에 올리면 온 사이트
    HTML 에 박힌다(`BLAME_JS` 와 같은 자리)."""
    r = codeview.handle(f"/code/edge/main/blob/{DOCROOT}/setting/auditLog.xml", {})
    assert ui.SCREENPREV_JS in r.body
    assert "height:" in css_rule(ui.CSS, ".wsqprev iframe")
    # 호스트는 브라우저가 준다 — `location.host` 는 포트를 달고 와 `이름:8097:8100` 이 된다.
    assert "location.hostname" in ui.SCREENPREV_JS
    assert "location.host+" not in ui.SCREENPREV_JS.replace(" ", "")
    assert config.PREVIEW_PORT != 8097      # 포트가 갈리는 것이 격리의 전부다


def test_preview_button_is_absent_outside_the_doc_root(screenrepo):
    """doc root 밖 화면 xml 은 미리보기 서버가 **표현할 수 없다** — 버튼도 안 낸다.

    `/p/<repo>/<sha>/<path>` 의 경로는 언제나 doc root 아래로만 번역된다
    (`preview._resolve`). 밖을 가리키는 버튼은 눌러도 404 다."""
    path, _sha = screenrepo
    _commit(path, "[#380] doc root 밖 화면", **{"other/ui/outside.xml": SCREEN_XML})
    _unpack()
    r = codeview.handle("/code/edge/main/blob/other/ui/outside.xml", {})
    assert r.code == 200
    assert "화면 미리보기" not in r.body


# ── 리뷰 수리(#380) — 총계 스코프 · 장 경계 · pager 손잡이 · 정의 카드 비용 ──

@pytest.fixture
def exactrepo(repo):
    """히트가 **정확히 한 장**(`HITS_PAGE`=300줄) — 100파일 × 3줄.

    경계값이라야 `>=` 와 `>` 가 갈린다. 315줄짜리 `pagerepo` 로는 상한을 딱
    맞춘 질의를 못 만들어, 잘림 판정이 한 칸 이르게 서는 결함이 그대로 통과한다.
    """
    path, _shas = repo
    files = {f"ex/f{i:03d}.java": "".join(f"  int v{j} = EXACTHIT + {j};\n" for j in range(3))
             for i in range(100)}
    _commit(path, "[#380] 경계 fixture", **files)
    return path


def test_total_counts_only_the_changed_scope(pagerepo, monkeypatch):
    """분모가 스코프를 무시하면 화면이 거짓말한다 — `ch=` 로 좁힌 검색의 총계는
    **그 파일들 안**의 수여야 한다(101파일 × 3줄 = 303 이지 315 가 아니다)."""
    files = [f"pg/f{i:03d}.java" for i in range(101)]
    monkeypatch.setattr(gitlog, "changed_files", lambda *a: files)
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "ch": ["main"]})
    assert r.code == 200
    assert "303줄 · 101파일 중 1–300" in r.body
    assert "315줄" not in r.body and "105파일" not in r.body


def test_exactly_one_page_is_not_truncated(exactrepo, monkeypatch):
    """정확히 300줄이면 다음 장은 **비어 있다** — `더 보기` 도 총계도 없어야 한다.
    상한에서 멈춘 것과 상한을 채우고 끝난 것을 못 가르면 빈 장으로 가는 링크가 뜬다."""
    called = []
    monkeypatch.setattr(codecache, "count", lambda *a, **k: called.append(1))
    r = codeview.handle("/code/edge/main/hits", {"q": ["EXACTHIT"]})
    assert r.code == 200
    assert "더 보기" not in r.body
    assert called == [], "안 잘렸는데 총계를 셌다"
    assert "300줄 · 100파일" in r.body
    assert r.body.count('class="hit row"') == codeview.HITS_PAGE


def test_page_one_never_shows_the_probe_line(pagerepo):
    """뒤가 더 있는지 보려고 한 줄을 더 읽는다 — 그 줄은 **판정 몫**이지 화면
    몫이 아니다. 실으면 꼬리가 `1–301` 이 되고 301번째 줄이 든 파일이 1·2페이지에
    겹쳐 나온다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"]})
    assert r.code == 200
    assert r.body.count('class="hit row"') == codeview.HITS_PAGE
    assert "중 1–300" in r.body
    assert "pg/f100.java" not in r.body       # 301번째 줄이 든 파일 — 2페이지 몫이다


def test_truncation_follows_the_probe_line_over_the_grep_flag(repo, monkeypatch):
    """넘겨 읽은 한 줄이 **있으면** 뒤는 더 있다 — `grep` 의 깃발이 아니라고 해도
    그렇다. 깃발은 상한에서 죽였는지만 말하고, 그 판정은 버린 줄까지 세는 총량으로
    서기 때문에 이 조각의 물음("다음 장이 있나")과 한 칸 어긋난다."""
    fake = [("a.java", i + 1, f"x{i}", ()) for i in range(codeview.HITS_PAGE + 1)]
    monkeypatch.setattr(codecache, "grep", lambda *a, **k: codecache.GrepResult(fake, False))
    monkeypatch.setattr(codecache, "count", lambda *a, **k: (999, 1))
    r = codeview.handle("/code/edge/main/hits", {"q": ["x"]})
    assert r.code == 200
    assert "더 보기" in r.body
    assert r.body.count('class="hit row"') == codeview.HITS_PAGE


def test_truncation_keeps_the_grep_flag_when_rows_were_dropped(repo, monkeypatch):
    """반대 방향 — `grep` 이 상한에서 죽였는데 그 사이 못 읽은 줄(유효하지 않은
    UTF-8 은 건너뛴다)이 있어 히트가 상한에 못 미칠 수 있다. 그때도 뒤는 더 있다."""
    fake = [("a.java", i + 1, f"x{i}", ()) for i in range(codeview.HITS_PAGE - 5)]
    monkeypatch.setattr(codecache, "grep", lambda *a, **k: codecache.GrepResult(fake, True))
    monkeypatch.setattr(codecache, "count", lambda *a, **k: (999, 1))
    r = codeview.handle("/code/edge/main/hits", {"q": ["x"]})
    assert r.code == 200
    assert "더 보기" in r.body


def test_more_link_keeps_cross_repo_and_extra_refs(pagerepo, monkeypatch):
    """장을 넘길 때 `repos=`·`refs=` 를 떨어뜨리면 2페이지에서 절이 통째로
    사라진다. 경로도 **재조회 URL 과 같은 본 저장소·ref** 여야 한다 — 절마다 제
    저장소로 만들면 주소창이 남의 저장소 질의를 지금 경로에 붙인다."""
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(pagerepo))
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["PAGEHIT"], "repos": ["claude:main"], "refs": ["feature/x"]})
    assert r.code == 200
    hrefs = re.findall(r'data-page href="([^"]+)">더 보기<', r.body)
    assert hrefs, r.body[-1500:]
    for h in hrefs:
        assert h.startswith("/code/edge/main/hits?"), h
        assert "repos=claude%3Amain" in h, h
        assert "refs=feature%2Fx" in h, h


def test_following_the_more_link_keeps_every_section(pagerepo, monkeypatch):
    """더 보기를 그대로 따라간 2페이지에 절이 전부 살아 있어야 한다 — 하나가
    사라지면 사용자는 그 저장소엔 없다고 읽는다."""
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(pagerepo))
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["PAGEHIT"], "repos": ["claude:main"]})
    m = re.search(r'data-page href="([^"]+)">더 보기<', r.body)
    assert m, r.body[-1500:]
    href = m.group(1).replace("&amp;", "&")
    path, _, qs = href.partition("?")
    r2 = codeview.handle(path, urllib.parse.parse_qs(qs))
    assert r2.code == 200
    assert "<b>EdgeSquare · main</b>" in r2.body
    assert "<b>claude-home · main</b>" in r2.body


def test_page_nav_is_rendered_once_for_the_whole_fragment(pagerepo, monkeypatch):
    """장 이동 손잡이는 조각에 **하나**다 — 절마다 그리면 같은 주소의 단추가 절
    수만큼 서고, 읽는 사람은 그 중 어느 것이 무엇인지 못 가른다. 자리는 절
    **뒤**다(장은 조각 전체의 성질이지 한 절의 성질이 아니다)."""
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(pagerepo))
    r = codeview.handle("/code/edge/main/hits",
                        {"q": ["PAGEHIT"], "repos": ["claude:main"], "refs": ["feature/x"]})
    assert r.code == 200
    assert r.body.count('<b>') >= 3, "절이 여럿이라야 겹침을 잰다"
    assert r.body.count('class="pagenav"') == 1
    assert r.body.count(">더 보기<") == 1
    assert r.body.rindex('class="pagenav"') > r.body.rindex('class="card hits"')
    # 결과 머리의 `더 보기 →`(이슈 #390 보정 1)는 **같은 주소의 다른 자리**지 절마다
    # 서는 손잡이가 아니다 — 조각 전체에 하나여야 한다.
    assert r.body.count('class="morelink"') == 1
    assert r.body.count('class="hitshead"') == 1


def test_page_nav_still_offers_the_way_back_from_an_empty_page(pagerepo):
    """끝을 넘어선 장에서도 `이전` 은 나와야 한다 — 막다른 길이 되면 손으로 친
    `off` 로 들어온 사용자가 못 돌아온다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "off": ["3000"]})
    assert r.code == 200
    assert r.body.count('class="pagenav"') == 1
    assert ">이전<" in r.body and ">더 보기<" not in r.body


def test_section_past_its_end_does_not_claim_no_matches(pagerepo):
    """`off` 가 그 절의 끝을 넘어 비었을 뿐인데 `일치 없음` 이라고 하면 거짓말이다
    — 1페이지엔 있었다. 첫 장의 진짜 0건과 문구가 갈려야 한다."""
    r = codeview.handle("/code/edge/main/hits", {"q": ["PAGEHIT"], "off": ["3000"]})
    assert r.code == 200
    assert "일치 없음" not in r.body
    assert "이 장에는 없다" in r.body
    assert "이전" in r.body
    first = codeview.handle("/code/edge/main/hits", {"q": ["NOSUCHTOKENXYZ"]})
    assert "일치 없음" in first.body and "이 장에는 없다" not in first.body


def test_defs_card_shows_once_on_the_first_section(symsnap, repo):
    """절이 여럿이어도 카드는 **첫 절에 한 번** 낸다. 절마다 내면 색인 슬롯이
    2개(`symbols.LOADED_MAX`)인데 절은 8개(`REFS_MAX`)까지라 서로를 밀어내며
    매 타건 최대 8회 판다. 절을 세어 통째로 끄면 비용이 요구하지 않는 기능
    손실이다 — 횡단을 켜 둔 사용자가 정의 딥링크를 영영 못 본다(재리뷰 I-B)."""
    one = codeview.handle("/code/edge/main/hits", {"q": ["ClusterSseEmitterService"]})
    assert one.code == 200 and one.body.count('class="card defs"') == 1
    two = codeview.handle("/code/edge/main/hits",
                          {"q": ["ClusterSseEmitterService"], "refs": ["feature/x"]})
    assert two.code == 200
    assert two.body.count('class="card defs"') == 1, "절마다 카드를 냈거나 아예 안 냈다"


def test_defs_card_loads_the_index_once_per_query(symsnap, repo, monkeypatch):
    """비용이 진짜로 안 드는지 본다 — 카드 개수만으로는 색인을 몇 번 팠는지
    모른다(`symbols.load` 는 캐시를 지나 파싱까지 간다)."""
    calls = []
    monkeypatch.setattr(codeview.symbols, "load", lambda p: calls.append(p))
    codeview.handle("/code/edge/main/hits",
                    {"q": ["ClusterSseEmitterService"], "refs": ["feature/x"]})
    assert len(calls) == 1, f"질의 하나에 색인을 {len(calls)}회 팠다: {calls}"


def test_trace_waiting_for_a_snapshot_stays_a_fragment(repo, monkeypatch):
    """추적은 푼 판이 있어야 답한다 — 다른 쪽이 푸는 중이면 조각 모양으로 그렇다고 말한다. 시한을 넘긴 잠금이면 까닭과
    갈 곳을 낸다(이슈 #1329)."""
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=time.time() - 5))
    r = codeview.handle("/code/edge/main/trace/src/A.java", {"op": ["def"], "w": ["getName"]})
    assert r.code == 200 and r.body.startswith('<div class="trace"') and "<html" not in r.body.lower()
    assert "준비 중" in r.body
    age = config.CODE_PENDING_DEADLINE_SEC + 1
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=time.time() - age))
    r = codeview.handle("/code/edge/main/trace/src/A.java", {"op": ["def"], "w": ["getName"]})
    assert r.body.startswith('<div class="trace"') and "오래 걸린다" in r.body and f"{age}초째" in r.body
    assert 'href="/code/edge/main/changes">변경 목록으로' in r.body


# ── 새 커밋을 처음 열 때(이슈 #20668) — 본문과 레일을 먼저, 푼 판이 드는 것은 뒤에 ──────────

def _slots(html):
    return re.findall(r'data-late="(\w+)"', html)


@pytest.fixture
def held(repo, monkeypatch):
    """푸는 스레드를 붙들어 「아직 안 풀렸다」를 만든다. `held()` 를 부르면 끝까지 푼다."""
    started = []
    monkeypatch.setattr(codecache, "build_soon", lambda *key: started.append(key))

    def go():
        assert started, "풀기를 걸지 않았다"
        codecache._build(*started[-1])
    go.started = started
    return go


def test_first_open_draws_the_body_and_rail_without_unpacking(held, monkeypatch):
    monkeypatch.setattr(codecache, "snapshot", lambda *_a: pytest.fail("화면이 저장소를 풀었다"))
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert r.code == 200 and "getName" in r.body and "notes.txt" in r.body      # 본문과 레일(파일 나무)
    assert 'http-equiv="refresh"' not in r.body and _slots(r.body) == ["outline"]
    assert len(held.started) == 1
    for path in ("blob/doc/r.md", "blob/data/d.json", "blob/img/x.png", "tree/src", "blame/src/A.java", "raw/notes.txt"):
        r = codeview.handle("/code/edge/main/" + path, {})
        assert r.code == 200 and "준비 중" not in str(r.body), path
    assert codeview.handle("/code/edge/main/blob/no/such.java", {}).code == 404


def test_first_open_page_equals_the_unpacked_page_once_filled(held, monkeypatch):
    """채운 뒤의 화면은 푼 판으로 그린 화면과 같다 — 빈자리 밖은 처음부터 한 글자도 다르지 않다."""
    first = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    src = html_mod.unescape(re.search(r'data-late-src="([^"]+)"', first).group(1))
    path, _, qs = src.partition("?")
    assert codeview.handle(path, urllib.parse.parse_qs(qs)).body == '<div class="late-frag" data-again="1"></div>'
    held()
    frag = codeview.handle(path, urllib.parse.parse_qs(qs)).body
    outline = re.search(r'^<div class="late-frag">(.*)</div>$', frag, re.S).group(1)
    assert "아웃라인 1" in outline and 'href="#L1"' in outline
    full = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    assert not _slots(full)
    filled = re.sub(r'<div data-late="outline">.*?</div></div></div>', lambda _m: outline, first, count=1, flags=re.S)
    filled = re.sub(r'<script data-late-src=.*?</script>', "", filled, flags=re.S)
    assert filled == full


def test_first_open_screen_card_stands_whole_with_a_locked_button(screenrepo, held):
    """화면 미리보기 카드는 처음부터 온전히 선다 — 뒤에 달라지는 것은 단추가 풀리는 것뿐이라 본문이 밀리지 않는다."""
    path, _sha = screenrepo
    _commit(path, "다음", **{"notes.txt": "x\n"})
    url = f"/code/edge/main/blob/{DOCROOT}/setting/auditLog.xml"
    first = codeview.handle(url, {}).body
    assert _slots(first) == ["outline"]
    held()
    card = r'<div class="card wsqprev">.*?</div>'
    a, b = (re.search(card, x, re.S).group(0) for x in (first, codeview.handle(url, {}).body))
    assert '<button disabled data-late-btn="화면 미리보기" ' in a and ">화면 미리보기 — 준비 중</button>" in a
    assert a.replace('disabled data-late-btn="화면 미리보기" ', "").replace(" — 준비 중</button>", "</button>") == b


def test_first_open_follows_links_like_the_unpacked_page(repo, held):
    """저장소 안 파일을 가리키는 심링크는 푼 판처럼 가리키는 파일의 글을 낸다. 바깥·폴더를 가리키면 둘 다 링크 글자다."""
    path, _ = repo
    os.makedirs(path / "kit/bin")
    os.symlink("../../src/A.java", path / "kit/bin/A.java")
    os.symlink("../../src", path / "kit/bin/dir")
    os.symlink("A.java", path / "kit/bin/again")
    os.symlink("/etc/hostname", path / "kit/bin/out")
    _commit(path, "links", **{"kit/bin/plain": "../../src/A.java", "run.bat": "echo 1\necho 2\n", ".gitattributes": "*.bat text eol=crlf\n"})
    names = ("A.java", "dir", "out", "plain", "again", "../../run.bat")

    def raws():
        return [codeview.handle("/code/edge/main/raw/" + os.path.normpath("kit/bin/" + n), {}).body for n in names]
    first = raws()
    assert b"getName" in first[0] and first[1:4] == [b"../../src", b"/etc/hostname", b"../../src/A.java"]
    assert first[4] == first[0] and first[5] == b"echo 1\r\necho 2\r\n"
    held()
    assert raws() == first


def test_first_open_says_why_when_unpacking_failed(held, monkeypatch):
    first = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    monkeypatch.setattr(codecache, "_pipe", lambda *_a, **_k: (_ for _ in ()).throw(gitlog.GitError("디스크가 찼다")))
    held()
    src = html_mod.unescape(re.search(r'data-late-src="([^"]+)"', first).group(1)).partition("?")
    r = codeview.handle(src[0], urllib.parse.parse_qs(src[2]))
    assert "data-again" not in r.body and 'data-why="' in r.body and r.body.count("디스크가 찼다") == 2
    monkeypatch.setattr(codeview, "render_late", lambda *_a: (_ for _ in ()).throw(OSError("못 읽었다")))
    r = codeview.handle(src[0], urllib.parse.parse_qs(src[2]))
    assert 'data-why="못 읽었다"' in r.body, "까닭이 없으면 화면이 다 풀린 줄 알고 단추를 푼다"


# ── IDE 형 진입점 `/changes`·칩·트리 표식·랜딩(이슈 #695 M) ─────────────────

_PNG_A = b"\x89PNG\r\n\x1a\n\x00" + b"A" * 40      # NUL 이 있어야 git 이 이진으로 센다
_PNG_B = b"\x89PNG\r\n\x1a\n\x00" + b"B" * 80


@pytest.fixture
def changes_wt(tmp_path, monkeypatch):
    """저장소 + 브랜치 `feat` 를 잡은 워크트리 하나(`test_livediff::wt` 와 같은 처방).
    feat 는 main 에서 갈라져 **커밋: 수정 2(하나는 이진)·추가 1·삭제 1**, **미커밋:
    수정 1·미추적 1** 을 든다 — 커밋 카드와 미커밋 카드가 서로 다른 답을 내는 최소 형상."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _g(repo, "init", "-q", "-b", "main")
    _commit(repo, "base", **{
        "src/a.py": "def a():\n    return 1\n",
        "src/keep.py": "x = 1\n",
        "doc/r.md": "# 제목\n\n본문\n",
        "img/logo.png": _PNG_A,
        "gone.txt": "지워질 파일\n"})
    work = tmp_path / "feat-wt"
    _g(repo, "worktree", "add", "-q", "-b", "feat", str(work))
    _commit(work, "커밋된 변경", **{"src/a.py": "def a():\n    return 2\n",
                                "img/logo.png": _PNG_B,
                                "src/new_mod.py": "y = 2\n"})
    _g(work, "rm", "-q", "gone.txt")
    _g(work, "commit", "-q", "-m", "삭제")
    (work / "doc/r.md").write_text("# 제목\n\n본문 고침\n")
    (work / "new.txt").write_text("새로 만든 것\n")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo),))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    codeview._BRANCH_MAP_CACHE.clear()
    codeview._CHANGED_SET_CACHE.clear()
    return repo, work


def _row_of(body, needle):
    """needle 을 담은 `.row` 하나 — 앞의 `<div class="row">`/`<a class="row"` 부터 그 행의 끝까지."""
    i = body.index(needle)
    start = max(body.rfind('<div class="row">', 0, i), body.rfind('<a class="row"', 0, i))
    end = body.index("</div></div>", i) + len("</div></div>")
    return body[start:end]


def test_changes_lists_committed_rows_grouped_with_pills_and_links(changes_wt):
    repo, work = changes_wt
    mb, sha = _g(repo, "rev-parse", "main"), _g(repo, "rev-parse", "feat")
    r = codeview.handle("/code/edge/feat/changes", {})
    assert r.code == 200 and "조회 실패" not in r.body
    body = r.body
    # 상태 알약 — livediff.CODE_LABEL 의 말 그대로
    assert '<span class="pill ok">추가</span> new_mod.py' in body
    assert '<span class="pill warn">수정</span> a.py' in body
    assert '<span class="pill bad">삭제</span> gone.txt' in body
    # 삭제 행은 blob·log 가 없다(스냅샷에 없는 경로) — diff 만
    gone = _row_of(body, "삭제</span> gone.txt")
    assert "/code/edge/feat/blob/gone.txt" not in gone and "/code/edge/feat/log/gone.txt" not in gone
    assert f"/code/edge/feat/diff/gone.txt?a={mb}&amp;b={sha}" in gone
    a_row = _row_of(body, "수정</span> a.py")
    assert "/code/edge/feat/blob/src/a.py" in a_row and "/code/edge/feat/log/src/a.py" in a_row
    assert f"/code/edge/feat/diff/src/a.py?a={mb}&amp;b={sha}" in a_row
    assert "+1 −1" in a_row
    assert "바이너리" in _row_of(body, "수정</span> logo.png")         # 이슈 #1374 결정 75·C38(옛 말 「이진」)
    # 디렉터리 소제목(결정 37 — 「/」 뒤 줄바꿈하는 `.chsect`) + 요약 줄(갈림점 접두)
    sect = '<div class="sect chsect"><span class="p">{}</span></div>'.format
    assert sect("src/") in body and sect("/") in body
    assert body.index(sect("/")) < body.index(sect("img/")) < body.index(sect("src/"))
    assert f'갈림점 <code title="{mb}">{mb[:10]}</code> · 변경 4개 · +2 −2' in body      # new_mod +1 · a.py +1−1 · gone −1
    # 요약 줄이 `.rows` 앞이라 감사 K 의 첫-자식 규칙이 이 카드엔 안 걸린다
    assert '<p class="meta">기준 <code>main</code>' in body
    assert body.index('<p class="meta">기준 <code>main</code>') < body.index(sect("/"))


def test_changes_row_body_is_the_44px_link(changes_wt):
    """행 본체가 `a.row-main` 이다 — 폰에서 「파일·diff·이력」 인라인 링크만 두면 44px
    타깃이 0건이다(8199 after 스윕 실측 폰 small 291). 감사 I 의
    `.row:has(>a.row-main){min-height:44px}` 가 이 모양을 잰다. 본체 목적지는 blob,
    삭제 행은 diff(스냅샷에 없는 경로라 blob 이 404)."""
    repo, work = changes_wt
    mb, sha = _g(repo, "rev-parse", "main"), _g(repo, "rev-parse", "feat")
    body = codeview.handle("/code/edge/feat/changes", {}).body

    def row(needle):
        # `_row_of` 는 `</div></div>` 로 끝을 잡는데 곁 링크 없는 행은 `</a></div>` 로
        # 끝난다 — 다음 행·소제목 앞까지가 이 행이다.
        i = body.index(needle)
        start = body.rfind('<div class="row">', 0, i)
        nxt = [j for j in (body.find('<div class="row">', i), body.find('<div class="sect', i)) if j != -1]
        return body[start:min(nxt)] if nxt else body[start:]

    a_row = row("수정</span> a.py")
    assert '<a class="row-main" href="/code/edge/feat/blob/src/a.py">' in a_row
    assert a_row.count("<a ") == a_row.count("</a>") == 3           # 본체 + diff + 이력
    gone = row("삭제</span> gone.txt")
    assert f'<a class="row-main" href="/code/edge/feat/diff/gone.txt?a={mb}&amp;b={sha}">' in gone
    assert gone.count("<a ") == 1                                  # 곁 링크 없음


def test_changes_rejects_bad_base_with_zero_git(changes_wt, monkeypatch, tmp_path):
    """`base` 는 git argv 한 칸이 된다 — `_single_ref` 가 git 앞에 서야 한다. 그물은
    `_forbid_engine`(rev-parse 만 통과) — 검증 줄을 지우면 merge-base 가 Popen 에서
    죽어 「조회 실패」 페이지가 되고, 아래 경고 제목이 안 나온다."""
    probe = tmp_path / "injected"
    _forbid_engine(monkeypatch)
    for bad in (f"--output={probe}", "a..b", "-rf", "HEAD;ls"):
        r = codeview.handle("/code/edge/feat/changes", {"base": [bad]})
        assert r.code == 200, bad
        assert "견줄 base 를 받지 않았다" in r.body and "조회 실패" not in r.body, bad
        assert 'name="base"' in r.body, bad                          # 고칠 폼은 남는다
    assert not probe.exists()


def test_changes_ref_equal_to_base_says_no_divergence_not_no_changes(changes_wt):
    r = codeview.handle("/code/edge/main/changes", {})
    assert r.code == 200
    assert "갈라진 커밋이 없다" in r.body and "바뀐 파일이 없다" not in r.body
    assert 'name="base"' in r.body and 'value="main"' in r.body


def test_changes_unknown_base_is_an_alert_200(changes_wt):
    r = codeview.handle("/code/edge/feat/changes", {"base": ["nope-branch"]})
    assert r.code == 200 and "갈림점을 못 잡았다" in r.body and "nope-branch" in r.body
    assert 'name="base"' in r.body


def test_changes_truncates_loudly_at_changes_max(changes_wt, monkeypatch):
    many = {f"many/f{i:03d}.txt": ("A", None) for i in range(codeview.CHANGES_MAX + 1)}
    monkeypatch.setattr(gitlog, "name_status", lambda *a: many)
    r = codeview.handle("/code/edge/feat/changes", {})
    assert r.code == 200
    assert "목록을 잘랐다" in r.body and f"앞 {codeview.CHANGES_MAX}개만" in r.body and "301개" in r.body
    assert codeview.CHANGES_MAX == 300
    assert r.body.count('<span class="pill ok">추가</span> f') == 300


def test_changes_uncommitted_card_only_for_a_single_worktree_branch(changes_wt, monkeypatch):
    repo, work = changes_wt
    r = codeview.handle("/code/edge/feat/changes", {})
    body = r.body
    assert "미커밋 — 워크트리 feat-wt" in body and 'href="/live/feat-wt"' in body   # 관전 화면 링크는 그대로
    assert 'href="/code/edge/feat/blob/doc/r.md"' in body
    assert 'href="/code/edge/feat/blob/new.txt"' in body                  # 새 파일도 같은 작업 트리 화면
    assert "미커밋 2개" in body
    # sha 로 열면 미커밋 카드가 없다(커밋 목록은 그대로)
    sha = _g(repo, "rev-parse", "feat")
    r = codeview.handle(f"/code/edge/{sha}/changes", {})
    assert "미커밋" not in r.body and "수정</span> a.py" in r.body
    # 워크트리 둘이 같은 브랜치를 잡으면(모호) 카드도 안내도 없다
    monkeypatch.setattr(codeview.codeopen, "branch_map",
                        lambda repos=None: {"feat": [str(work), str(work) + "-2"]})
    codeview._BRANCH_MAP_CACHE.clear()
    r = codeview.handle("/code/edge/feat/changes", {})
    assert "미커밋" not in r.body and "수정</span> a.py" in r.body


def test_changes_uncommitted_git_failure_is_a_card_note(changes_wt, monkeypatch):
    def boom(*a, **k):
        raise gitlog.GitError("status 죽음")
    monkeypatch.setattr(livediff, "changes", boom)
    r = codeview.handle("/code/edge/feat/changes", {})
    assert r.code == 200 and "미커밋 조회 실패" in r.body and "status 죽음" in r.body
    assert "수정</span> a.py" in r.body                                    # 커밋 카드는 산다


def test_changes_skips_the_snapshot(changes_wt, monkeypatch):
    """처음 여는 브랜치도 「스냅샷 준비 중」 없이 바로 변경 목록이다 — git 만 쓴다."""
    monkeypatch.setattr(codeview, "get_snap", lambda *_a: codecache.Pending(since=0))
    r = codeview.handle("/code/edge/feat/changes", {})
    assert r.code == 200 and "준비 중" not in r.body and "수정</span> a.py" in r.body


def test_tree_marks_changed_files_and_dirs_and_caches_the_set(changes_wt, monkeypatch):
    argv = []
    real = gitlog._git
    monkeypatch.setattr(codeview.gitlog, "_git", lambda p, *a: argv.append(a) or real(p, *a))
    # `wt=0` — 이 테스트가 재는 것은 **커밋 표식과 캐시 계약**이다(#746 Task 6 이후
    # `feat` 는 기본으로 작업 트리 모드라 안 붙이면 doc/ 배지·--name-status 호출
    # 수가 달라진다 — 작업 트리 쪽 표식은 새 테스트가 잰다).
    r = codeview.handle("/code/edge/feat/tree/src", {"wt": ["0"]})
    assert r.code == 200
    assert '<div class="row-name">a.py <span class="pill warn">수정</span></div>' in r.body
    assert '<div class="row-name">new_mod.py <span class="pill ok">추가</span></div>' in r.body
    assert '<div class="row-name">keep.py</div></div></a>' in r.body        # 안 바뀐 행은 그대로
    root = codeview.handle("/code/edge/feat/tree", {"wt": ["0"]})
    assert '<div class="row-name">src/ <span class="badge">변경 2</span></div>' in root.body
    assert '<div class="row-name">img/ <span class="badge">변경 1</span></div>' in root.body
    assert '<div class="row-name">doc/</div></div></a>' in root.body
    assert "gone.txt" not in root.body                                       # 삭제된 경로는 트리에 없다
    assert sum(1 for a in argv if "--name-status" in a) == 1, argv           # 두 렌더에 집합 한 번
    assert sum(1 for a in argv if a and a[0] == "merge-base") == 2, argv     # 갈림점은 매번(키 갱신)


def test_branch_added_file_deleted_in_worktree_still_marked_deleted(changes_wt):
    """P55(이슈 #746, 독립 점검 실측) — `src/new_mod.py` 는 `changes_wt` 의 "커밋된
    변경"으로 이 브랜치에 새로 생겼다. 그 파일을 지금 작업 트리에서 미커밋으로
    지우면 갈림점(main) 대비 순증감이 0이라 `ch_all`(merge-base 대비)에 이 경로가
    안 잡힌다 — 표식이 통째로 빠져 트리·레일 둘 다 "깨끗한 파일" 처럼 보였다.
    `ch_head`(HEAD 대비)는 이 지움을 그대로 D 로 내므로 그 표식을 얹는다."""
    repo, work = changes_wt
    (work / "src/new_mod.py").unlink()
    tree = codeview.handle("/code/edge/feat/tree/src", {}).body
    assert '<div class="row-name">new_mod.py <span class="pill bad">삭제</span></div>' in tree
    rail = _rail_of(codeview.handle("/code/edge/feat/blob/src/a.py", {}).body)
    row = _file_row(rail, "src/new_mod.py")
    assert '<span class="pill bad">삭제</span>' in row and 'class="wdot"' in row


def test_tree_without_a_usable_base_has_no_marks_and_no_error(repo):
    """edge 의 base(develop)가 이 저장소에 없다 — merge-base 실패는 빈 집합이다."""
    codeview._CHANGED_SET_CACHE.clear()
    r = codeview.handle("/code/edge/main/tree/src", {})
    assert r.code == 200 and "조회 실패" not in r.body
    assert '<div class="row-name">A.java</div></div></a>' in r.body
    assert 'class="badge"' not in r.body and 'class="pill warn"' not in r.body


def test_rail_preexpands_the_ancestors_of_the_open_file(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert 'class="coderail"' in r.body
    assert '<aside class="coderail"' in r.body          # aside 여야 본문 칼럼 규칙을 안 탄다
    assert 'data-dir="src"' in r.body                   # 조상이 펼쳐져 있다
    assert ">A.java<" in r.body                         # 그 안의 파일이 이미 보인다
    assert 'class="tfile on"' in r.body                 # 보고 있는 파일 표시
    # 위 HTML 단언만으로는 `[:-1]`(파일 자신을 조상에서 뺀다) 변이를 못 잡는다 —
    # 파일 경로 문자열이 `opens` 에 끼어도 `_rail_rows` 는 **디렉터리**만 그
    # 집합을 확인해 관측 가능한 차이가 없다(변이 주입 실측). 함수 단위로 직접 잰다.
    assert codeview._open_dirs("src/A.java", []) == {"src"}


def test_rail_folder_links_are_real_links_with_a_fragment_twin(repo):
    r = codeview.handle("/code/edge/main/tree", {})
    href = codeview.url("edge", "main", "tree", "doc")
    frag = codeview.url("edge", "main", "tree", "doc", frag="1")
    assert f'href="{ui.esc(href)}"' in r.body           # 스크립트가 죽어도 이동으로 산다
    assert f'data-tree="{ui.esc(frag)}"' in r.body


def test_rail_tree_attribute_does_not_collide_with_the_shared_frag_loader(repo):
    """`data-frag` 는 사이트 전역 계약이다 — `ui.FRAG_JS`(모든 화면 쉘에 실린다)가
    페이지 로드 즉시 `[data-frag]` 전부를 fetch 해 `replaceWith` 로 갈아 끼운다.
    레일의 `.tdir` 가 그 속성을 쓰면 클릭 한 번 없이 뿌리 행이 자기 자식으로
    치환돼 `TREE_JS` 의 클릭·`x=` 동기화가 엉뚱한 노드를 잡는다(라이브 게이트
    실측 — curl 은 정상, 브라우저 DOM 만 깨짐). 레일 전용 속성은 `data-tree`
    여야 한다."""
    r = codeview.handle("/code/edge/main/tree", {})
    i = r.body.index('<aside class="coderail"')
    j = r.body.index("</aside>", i) + len("</aside>")
    rail = r.body[i:j]
    assert "data-frag" not in rail
    assert "data-frag" not in ui.TREE_JS


def test_tree_fragment_returns_only_children_in_the_fragment_root(repo):
    r = codeview.handle("/code/edge/main/tree/doc", {"frag": ["1"]})
    assert r.code == 200
    assert r.body.startswith('<div class="tree-frag">')
    assert "<!doctype" not in r.body and "<aside" not in r.body
    assert ">r.md<" in r.body


def test_tree_fragment_of_a_missing_dir_is_a_fragment_404(repo):
    r = codeview.handle("/code/edge/main/tree/nope", {"frag": ["1"]})
    assert r.code == 404 and r.body.startswith('<div class="tree-frag">')


def test_rail_honors_hand_opened_dirs_from_the_address(repo):
    r = codeview.handle("/code/edge/main/tree", {"x": ["doc"]})
    assert ">r.md<" in r.body                           # 현재 경로와 무관한데 펼쳐져 있다


def test_rail_is_absent_in_panel_mode_and_on_the_landing(repo):
    # 대조: chrome 켜짐 + 화면 모드에서는 레일이 **선다** — 이 대조가 없으면
    # 아래 두 부재 단언은 레일이 아예 없어도(구현 전) 거저 통과한다(fail-open).
    assert 'class="coderail"' in codeview.handle("/code/edge/main/tree", {}).body
    assert 'class="coderail"' not in codeview.handle("/code", {}).body
    ui.set_chrome(False)
    try:
        assert 'class="coderail"' not in codeview.handle("/code/edge/main/tree", {}).body
    finally:
        ui.set_chrome(True)


def test_rail_survives_a_pending_snapshot(repo, monkeypatch):
    """`render_changes` 는 스냅샷을 기다리지 않는다(#695) — 레일도 기다리면 안 된다.

    **브리프 원안과 다르다(deviation)**: `codecache.load` 를 `None` 으로 모의하면
    (스냅샷을 진짜로 한 번도 안 뜬 상태와 같은 값이다) pre-existing
    `test_changes_skips_the_snapshot`(온 페이지에 "준비 중" 이 없어야 한다는
    계약, `changes_wt`·`get_snap` 만 모의·`codecache.load` 는 실제로 실행돼
    똑같이 `None` 을 낸다)와 정면으로 부딪힌다 — 코드 경로가 똑같은 입력
    (`snap=None`)을 받으므로 어느 한쪽을 반드시 꺾어야 하는데, pre-existing
    테스트는 고칠 수 없다. `_rail` 을 고쳐 `None`(안 뜸)과 `Pending`(뜨는 중)을
    가른다: `None` 은 "준비 중" 아닌 다른 문구, 실제로 뜨는 중인 상태만 이
    문구를 낸다. 그래서 여기서는 `codecache.load` 를 `Pending` 으로 모의해
    그 진짜 뜨는-중 갈래를 겨냥한다(`codecache.load` 의 실제 반환형은
    `Snap|None` 뿐이지만, `_rail` 의 계약은 `Snap`·`Pending`·`None` 셋을 다
    받는다고 명시하므로 이 모의는 그 방어적 갈래를 검증한다)."""
    monkeypatch.setattr(codeview, "get_snap", lambda k, s: codecache.Pending(since=0.0))
    monkeypatch.setattr(codeview.codecache, "load", lambda k, s: codecache.Pending(since=0.0))
    r = codeview.handle("/code/edge/main/changes", {})
    assert r.code == 200 and 'class="coderail"' in r.body
    assert "준비 중" in r.body                           # 자리만 잡고 사실을 말한다


def test_rail_on_a_never_snapshotted_branch_says_so_without_get_snap(repo, monkeypatch):
    """리뷰 지적(라운드 1): `codecache.load()` 는 실제로 `Snap`·`None` 둘만 낸다
    (`Pending` 은 절대 안 낸다) — 위 테스트는 방어망(그물)이지, 진짜 첫 방문
    (`/changes`·검색 화면에서 이 ref 의 스냅샷을 한 번도 안 뜬 상태)을 재지
    않는다. `codecache.load` 를 실물 그대로 `None` 으로 모의하고, `get_snap`
    은 아예 안 불려야 한다는 계약(#695 M)을 "안 불렸겠지" 추정이 아니라
    호출되면 바로 실패하도록 단언한다."""
    def _must_not_call(k, s):
        raise AssertionError("get_snap 이 불렸다 — render_changes/render_search 는 스냅샷을 스스로 안 잡는다")
    monkeypatch.setattr(codeview, "get_snap", _must_not_call)
    monkeypatch.setattr(codeview.codecache, "load", lambda k, s: None)
    r = codeview.handle("/code/edge/main/changes", {})
    assert r.code == 200 and 'class="coderail"' in r.body
    assert "아직 스냅샷이 없다" in r.body
    assert "준비 중" not in r.body                        # #695 의 기존 계약(진행 신호가 없다)
    r = codeview.handle("/code/edge/main", {})
    assert r.code == 200 and 'class="coderail"' in r.body
    assert "아직 스냅샷이 없다" in r.body
    assert "준비 중" not in r.body


def test_rail_ships_the_inplace_expand_script(repo):
    r = codeview.handle("/code/edge/main/tree", {})
    assert "_codetree" in r.body


def test_rail_has_a_name_filter_that_asks_the_server(repo):
    """트리 필터(#717 눈 게이트 2·3) — 레일 머리(sticky `.railtop`) 안의 맨 입력 하나.
    폼이 아니어야 하고(Enter 가 아무 데도 안 간다) `data-tree` 계약은 그대로다.
    입력은 서버 `tree?frag=1&q=` 로 가고, 비우면 `.railbody` 를 되돌린다."""
    r = codeview.handle("/code/edge/main/tree", {})
    rail = r.body.split('class="coderail"')[1].split("</aside>")[0]
    assert rail.index('class="railtop"') < rail.index('class="railhead"') < rail.index('<input class="treefind"')
    assert 'type="search" placeholder="트리에서 찾기 (t)"' in rail
    assert "<form" not in rail and 'class="railbody"' in rail
    assert 'data-tree="' in r.body
    assert ".coderail .railtop{position:sticky;top:0" in ui.CSS
    # 스크립트: 디바운스 fetch → 몸통 교체, 빈 입력 → 되돌림, 실패 → 로컬 필터 폴백.
    js = ui.TREE_JS
    assert "searchParams.set('frag','1')" in js and "searchParams.set('q',q)" in js
    assert "body.innerHTML=saved" in js and "if(finding)return;" in js
    assert "if(!finding)filt();" in js          # 찾기 모드의 폴더 펼침은 로컬 거름을 안 받는다
    # 필터 칸에서 ↓/↑ 로 행을 고르고 Enter 로 연다(눈 게이트 2차) — 포커스는 칸에 남는다.
    assert "k!=='ArrowDown'&&k!=='ArrowUp'&&k!=='Enter'" in js and "classList.add('tcur')" in js
    assert "location.href=cur.href" in js and "cur.click()" in js
    assert ".coderail .tcur{outline:2px solid var(--accent)" in ui.CSS
    # 트리 칸 폭 손잡이(눈 게이트 3차) — 레일의 형제, 끌면 html 인라인 --tree, 부트가 복원.
    assert '<div class="railgrip"' in r.body and r.body.index("</aside>") < r.body.index('class="railgrip"')
    assert "setProperty('--tree',w+'px')" in js and "'wd.treew'" in js and "removeProperty('--tree')" in js
    assert "wd.treew" in ui.NAVFOLD_BOOT_JS and "left:calc(var(--rail) + var(--tree) - 3px)" in ui.CSS
    # 폴백 거름도 같은 패턴 규칙을 갖는다
    assert "function rx(q)" in js and "split('|')" in js and "split('*')" in js
    # escape 줄은 **실제 JS 글자**로 잰다 — 파이썬 비-raw 문자열이라 `\\` 한 겹이 빠지면
    # 브라우저에서 TREE_JS 전체가 SyntaxError 로 죽는다(2026-09-22 실측: 필터·펼침·손잡이 전부 정지).
    assert "replace(/[.+?^${}()[\\]\\\\]/g,'\\\\$&')" in js
    assert "'tf-off'" in js and ".coderail .tf-off{display:none}" in ui.CSS
    # 단축키 t 가 이 칸으로 온다(셸 KEYS_JS) — 키 목록 화면에도 실린다.
    assert "case 't':e.preventDefault();if(!focusTree())pinKey();" in ui.KEYS_JS   # 트리 칸이 없으면 고정(이슈 #20252 판 4)
    # 「파일 안 찾기」도 같은 손(눈 게이트 4차): f 로 칸에 가고, 칸 안 ↓/↑ 가 걸린 줄을 오간다.
    import keys_page
    assert "case 'f':e.preventDefault();if(!focusFind())talkFind();" in ui.KEYS_JS   # 칸이 없으면 대화 찾기 판(이슈 #20301 판단 15)
    assert "if(f&&e.target===f){" in ui.BLOB_JS and "step(dir)||walk(dir,1,false)||startCursor()" in ui.BLOB_JS
    assert "function startCursor()" in ui.BLOB_JS       # 빈 칸에서 ↓ 는 커서를 세운다(9차)
    assert "f.focus({preventScroll:true})" in ui.BLOB_JS and ".code .l.fcur{" in ui.CSS
    # Esc 는 필터를 풀되 커서를 남기고(5차), 칸 밖 ↓/↑ 는 커서가 있을 때만 전 줄을 걷는다.
    assert "if(e.key==='Escape'){" in ui.BLOB_JS and "function walk(dir,count,shift)" in ui.BLOB_JS
    assert "if(i<0)return false;" in ui.BLOB_JS.split("function walk(dir,")[1].split("return true;")[0]
    assert any("커서 줄" in d for _k, d in keys_page.FIXED)
    # 화살표는 반복 keydown 도 먹는다(길게 누르면 줄이 흐른다, 6차) — 공통 가드에 e.repeat 가 없고 n/N 만 거른다.
    blob_keys = ui.BLOB_JS.split("function walk(dir,count,shift)")[1]
    # 7차: PgDn/PgUp 은 한 화면씩, Shift 는 진짜 DOM 선택(줄 번호 제외), Ctrl+C 는 커서 줄, e 는 code-server.
    assert "e.key==='PageDown'||e.key==='PageUp'" in blob_keys and "e.shiftKey" in blob_keys
    assert "sel.addRange(r)" in ui.BLOB_JS
    assert "user-select:none" in ui.CSS.split("\n.code .ln{")[1].split("}")[0]   # 줄 번호는 복사본에 안 든다
    assert "kc==='c'&&!editing" in blob_keys and "select(all,i,i)" in blob_keys   # 물리 자리(#20292 가6)
    assert "a[href*=\"gotoLineMode\"]" in blob_keys and "window.open(ed.getAttribute('href'),'_blank','noopener')" in blob_keys
    # 8차: 선택 확장·축소 — w/Shift+W(+Alt+Shift+→/←). Ctrl+W 는 브라우저 예약이라 안 쓴다.
    sel_js = ui.BLOB_JS.split("선택 확장·축소(#717")[1]
    assert "function candidates(m,S)" in sel_js and "stack.push(S)" in sel_js and "stack.pop()" in sel_js
    assert "kc==='w'&&!e.ctrlKey" in sel_js and "kc==='w'&&e.shiftKey" in sel_js   # 물리 자리(#20292 가6) — W 는 Shift 로 가른다
    assert "'ArrowRight'&&e.altKey&&e.shiftKey" in sel_js
    assert any("선택 확장" in d for _k, d in keys_page.FIXED)
    # 10차: 글자 커서 — ←/→(Ctrl 낱말)·Home/End·Shift 선택, .kcaret 로 그린다. 이음표·점 식별자 층.
    assert "function hmove(dir,shift,word)" in blob_keys and "function hedge(end,shift)" in blob_keys
    assert "sel.setBaseAndExtent(" in ui.BLOB_JS and "'ArrowLeft'||e.key==='ArrowRight'" in blob_keys
    assert ".kcaret{position:absolute" in ui.CSS and "\n.code{position:relative}" in ui.CSS
    assert "document.addEventListener('code-caret'" in sel_js and "이음표 식별자" in sel_js
    assert any("캐럿" in d for _k, d in keys_page.FIXED)
    # 11차: 줄 blame — b 키·blame 링크(data-annot)가 annot JSON 을 받아 띠를 끼운다.
    assert "'wd.annot'" in ui.ANNOT_JS and "k==='b'" in ui.ANNOT_JS and ".code.annot .bl{display:inline-block}" in ui.CSS
    assert "KeyB:'b'" in ui.ANNOT_JS   # 17회차: 한글 자판이 켜져 있어도 자리(e.code)로 읽는다
    assert "fetch(" not in ui.BLOB_JS          # 줄 blame 의 fetch 는 ANNOT_JS 에 산다(BLOB_JS 계약)
    assert any("줄 blame" in d for _k, d in keys_page.FIXED)
    assert "if(e.defaultPrevented||e.isComposing)return;" in blob_keys and "if(e.repeat||!marks().length)return;" in blob_keys
    assert any("파일 안 찾기" in d for _k, d in keys_page.FIXED)
    import keys_page
    assert any("트리 필터" in d for _k, d in keys_page.FIXED)


def test_tree_find_fragment_reaches_closed_folders_and_caps(repo):
    """닫힌 폴더 안의 파일도 찾는다(#717 눈 게이트 3) — 파일 일치는 조상이 펼쳐진 채
    서고, 폴더 이름 일치는 접힌 채 그 행만 선다. 상한을 넘으면 「더 좁혀라」."""
    path, _ = repo
    files = {f"deep/a/b/needle_{i}.txt": f"{i}" for i in range(3)}
    files["deep/needlebox/x.txt"] = "x"
    files["other/plain.txt"] = "p"
    _commit(path, "find", **files)
    def snap_of():
        return codecache.glance("edge", codeview.resolve_ref("edge", "main")[1])
    r = codeview.handle("/code/edge/main/tree", {"frag": ["1"], "q": ["needle"]})
    assert r.code == 200 and r.body.startswith('<div class="tree-frag">')
    assert r.body.count('class="tfile"') == 3 and "plain.txt" not in r.body
    assert 'class="tdir on" data-dir="deep"' in r.body            # 조상 — 펼침
    assert 'class="tdir on" data-dir="deep/a/b"' in r.body
    assert 'class="tdir" data-dir="deep/needlebox"' in r.body     # 이름 일치 — 접힘
    assert 'data-tree="/code/edge/main/tree/deep/needlebox?frag=1"' in r.body
    assert 'style="--d:2"' in r.body                              # 들여쓰기가 깊이를 따른다
    assert "일치하는 이름이 없다" in codeview.handle("/code/edge/main/tree", {"frag": ["1"], "q": ["zzz"]}).body
    # 패턴(눈 게이트 3차): `*` 는 아무 글자, `|` 는 또는 — 이름 단위 부분 일치·대소문자 무시.
    t, n, _ = codeview._find_tree(snap_of(), "nee*box|PLAIN")
    assert n == 2 and "needlebox" in t["d"]["deep"]["d"] and t["d"]["other"]["f"] == ["plain.txt"]
    assert codeview._find_tree(snap_of(), "needle_*|")[1] == 3      # 빈 갈래는 버린다
    assert codeview._find_tree(snap_of(), "|")[1] == 0              # 전부 빈 갈래 → 0
    assert codeview._name_matcher("a.b") .search("axb") is None     # `.` 은 글자 그대로
    # 상한 — 셈은 일치 항목 수(조상은 안 센다)
    snap = snap_of()
    tree, n, truncated = codeview._find_tree(snap, "needle", limit=2)
    assert n == 2 and truncated
    r2 = codeview.handle("/code/edge/main/tree", {"frag": ["1"], "q": ["needle"]})
    assert "더 좁혀라" not in r2.body
    # q 없는 조각은 종전 폴더 펼침 그대로
    r3 = codeview.handle("/code/edge/main/tree/deep", {"frag": ["1"]})
    assert 'data-dir="deep/a"' in r3.body and "needle_0" not in r3.body


def test_md_has_a_source_mode_handle_in_the_head(repo):
    """md 는 렌더가 기본이되 머리의 손잡이(`v=src`)가 원문 모드를 연다(#717 눈 게이트 6) — 원문
    모드는 찾기 칸·`#L` 앵커·BLOB_JS 를 갖고 렌더가 접이로 내려간다. 손잡이는 19회차에 보기 토글
    `[렌더 | 코드 | blame]` 의 「코드」가 됐다(「원문」은 raw 의 라벨이 됐다 — 종전 단언은 raw 링크에 걸려
    헛초록이 된다)."""
    path, _ = repo
    _commit(path, "mdsrc", **{"doc/n.md": "# 제목\n\n본문 alpha\n"})
    r = codeview.handle("/code/edge/main/blob/doc/n.md", {})
    assert 'href="/code/edge/main/blob/doc/n.md?v=src" data-view="code">코드</a>' in r.body
    assert 'data-view="render" aria-current="true">렌더</a>' in r.body
    assert 'id="mdraw"' in r.body and 'id="mdview"' not in r.body
    r2 = codeview.handle("/code/edge/main/blob/doc/n.md", {"v": ["src"]})
    assert 'href="/code/edge/main/blob/doc/n.md" data-view="render">렌더</a>' in r2.body
    assert 'data-view="code" aria-current="true">코드</a>' in r2.body
    assert 'id="mdview"' in r2.body and 'id="mdview" checked' not in r2.body
    assert 'id="mdraw"' not in r2.body and 'class="l" id="L3"' in r2.body
    assert 'id="codef"' in r2.body and "addEventListener('input'" in r2.body


def test_unknown_extension_says_so_instead_of_claiming_too_many_lines(repo):
    """pygments 가 모르는 확장자는 종전에 「2000줄 초과」라고 거짓말했다(#717 눈 게이트 5).
    XML 머리면 XML 로 강조하고, 아니면 「강조 문법이 없다」."""
    lines, mode = codeview.code_lines("a.zzz", "select 1\n")
    assert mode == "nohl-unknown"
    assert "강조 문법이 없다" in codeview._code_block(lines, mode) and "줄 초과" not in codeview._code_block(lines, mode)
    lines, mode = codeview.code_lines("p.csproj", '<?xml version="1.0"?>\n<Project/>\n')
    assert mode == "hl" and len(lines) == 2
    assert codeview.CODE_HL_MAX_LINES >= 8000


@pytest.mark.parametrize("path,text,lexer", [
    # #1666 — 확장자 없는 `bin/*` 는 shebang 으로(env 뒤 옵션·버전 꼬리 포함)
    ("bin/prose-check", '#!/usr/bin/env bash\nset -e\necho "$1"\n', "bash"),
    ("bin/x", "#!/bin/sh\nexit 0\n", "bash"),
    ("bin/y", "#!/usr/bin/env -S node --no-warnings\nconsole.log(1)\n", "javascript"),
    ("bin/z", "#!/usr/bin/python3.11\nprint(1)\n", "python"),
    # BOM 으로 시작하는 XML(.csproj 다수) — 종전엔 BOM 때문에 평문
    ("p.csproj", '﻿<?xml version="1.0"?>\n<Project/>\n', "xml"),
    # pygments 가 모르는 저장소 확장자
    ("q/date_desc.edql", '{\n  "gte": "${fromDate}"\n}\n', "json"),
    ("base.ddl", "CREATE TABLE t (a INT);\n", "sql"),
    # 꼬리표 사본은 원래 확장자로
    ("dev/dev-account.json.example", '{"a": 1}\n', "json"),
])
def test_fallback_lexer_covers_shebang_bom_and_repo_extensions(path, text, lexer):
    lx = codeview._fallback_lexer(path, text)
    assert lx is not None and lexer in lx.aliases
    lines, mode = codeview.code_lines(path, text)
    assert mode == "hl" and len(lines) == len(codeview._src_lines(text))


def test_shebang_without_known_interpreter_stays_unknown():
    _, mode = codeview.code_lines("bin/w", "#!/usr/bin/env frobnicate\nzzz\n")
    assert mode == "nohl-unknown"


def test_tree_page_and_rail_share_one_entry_lister(repo):
    dirs, files = codeview._dir_entries(codeview.get_snap("edge", codeview.resolve_ref("edge", "main")[1]), "")
    assert dirs == sorted(dirs) and files == sorted(files)
    assert "src" in dirs and "notes.txt" in files


def test_nav_chips_on_search_tree_and_changes_live_inside_the_head_card(changes_wt):
    """세 화면이 같은 세 칩을 내고 제 것만 켠다. 칩 띠는 **카드 안**이다 — 본문 첫
    요소로 서면 `ui.CSS` 의 `body > .top + .chips` 가 서브탭으로 보고 폰에서 걷는다."""
    want = {"/code/edge/feat/changes": "변경", "/code/edge/feat/tree": "트리", "/code/edge/feat": "검색"}
    for raw, active in want.items():
        body = codeview.handle(raw, {}).body
        for href, label in want.items():
            cls = "chip on" if label == active else "chip"
            assert f'<a class="{cls}" href="{href}">{label}</a>' in body, (raw, label)
        tree_cls = "chip on" if active == "트리" else "chip"       # 검색 머리줄의 「트리」 링크가 아니라 칩
        i = body.index(f'<a class="{tree_cls}" href="/code/edge/feat/tree">트리</a>')
        j = body.rfind('<div class="chips">', 0, i)
        assert j != -1, raw
        k = body.rfind('<div class="card"', 0, j)
        assert k != -1, raw
        between = body[k:j]
        assert between.count("<div") > between.count("</div>"), (raw, "칩 띠가 카드 밖이다")
        assert "<html" in body.lower()                                            # 페이지 골격은 그대로


def test_landing_puts_worktree_branches_first_with_counts_and_folds_the_rest(landing, monkeypatch):
    path, (s1, s2) = landing
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    fx = path.parent / "fx"                              # 저장소 밖 — 본 체크아웃의 미추적으로 안 잡힌다
    _g(path, "worktree", "add", "-q", str(fx), "feature/x")
    (fx / "notes.txt").write_text("고침\n")               # 미커밋 1
    for i in range(7):
        _dated_branch(path, f"b{i:02d}", f"subj{i:02d}", f"2030-01-{i + 1:02d}T00:00:00+09:00")
    first = codeview.handle("/code", {}).body
    # 첫 화면은 셈을 재지 않고 빈 칸만 둔다 — `/code/held-counts` 가 뒤에 채운다(이슈 #20060 판 4)
    assert "이 판" not in first and f'<span data-lcount="{os.path.realpath(fx)}"></span>' in first
    body = _filled(first)
    i_main = body.index('href="/code/edge/main/changes"')
    i_fx = body.index('href="/code/edge/feature%2Fx/changes"')
    i_b06 = body.index('href="/code/edge/b06/changes"')
    assert max(i_main, i_fx) < i_b06                                         # 워크트리 묶음이 먼저
    fx_row = _row_of(body, 'href="/code/edge/feature%2Fx/changes"')
    assert "워크트리 fx" in fx_row and "이 판 1개 · 미커밋 1개" in fx_row     # 이 판 = 갈림점 대비(미커밋 포함)
    # 기준(main)은 따로 선 줄이고 곁 링크 「변경 보기」가 변경 화면이다(이슈 #1374 결정 24·25)
    base_row = body[body.index('<div class="row lbase"'):]
    base_row = base_row[:base_row.index("변경 보기</a></div>")]
    assert 'href="/code/edge/main/tree"' in base_row and "이 판 0개 · 미커밋 0개" in base_row
    assert "이 판" not in _row_of(body, 'href="/code/edge/b06/changes"')   # 워크트리 없는 브랜치는 셈 없음
    # 워크트리 밖 7개 중 앞 5개만 펼치고 2개는 접이
    assert '다른 브랜치 <span data-fmore>2</span>개 더</summary>' in body
    i_fold = body.index("다른 브랜치 <span data-fmore>2</span>")
    assert body.index('href="/code/edge/b02/changes"') < i_fold < body.index('href="/code/edge/b01/changes"')
    assert body.count('class="row" href="/code/edge/') == 8                  # 내 워크트리 1 + 5 + 접이 2(기준은 따로)
    assert "브랜치·파일 이름 일부를 치면 저장소에서 바로 필터가 걸린다" in body          # 등록이 하나면 「두 저장소」가 아니다


def _filled(body):
    """첫 화면 뒤 `web/fetchpoll.js` 가 하는 일 — `/code/held-counts` 답으로 `data-lcount` 칸을 채운 본문."""
    import html as _html
    code, counts = codeview.held_counts_json({})
    assert code == 200
    return re.sub(r'<span data-lcount="([^"]*)"></span>', lambda m: counts.get(_html.unescape(m.group(1)), ""), body)


def test_landing_does_not_probe_worktrees(landing, monkeypatch):
    """첫 화면은 워크트리 셈 조회(`livediff.probe*`)를 부르지 않는다 — 셈 칸은 빈 채로 서고 쪽이 뒤에 채운다
    (이슈 #20060 판 4: 워크트리 97개에 git 434번이 첫 바이트를 5초로 만들었다)."""
    path, _shas = landing
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    fx = path.parent / "fx"
    _g(path, "worktree", "add", "-q", str(fx), "feature/x")

    def boom(*a, **k):
        raise AssertionError("첫 화면이 워크트리를 조회했다")
    for name in ("probe", "probe_all", "probe_all_cached"):
        monkeypatch.setattr(livediff, name, boom)
    r = codeview.handle("/code", {})
    assert r.code == 200
    assert f'<span data-lcount="{os.path.realpath(fx)}"></span>' in r.body
    assert f'<span data-lcount="{os.path.realpath(path)}"></span>' in r.body          # 기준(main)을 잡은 본 체크아웃
    assert 'data-heldcounts="/code/held-counts"' in r.body


def test_held_counts_json_probes_every_repo_once_with_the_old_wording(tmp_path, monkeypatch):
    """`/code/held-counts` — 등록 저장소 전부의 잡힌 워크트리를 `probe_all_cached` 한 번으로 재고 옛 줄의 문구 그대로 낸다.
    `/live` 허용목록 밖 저장소의 워크트리와 목록에 없는 워크트리는 빠진다."""
    repos = {k: tmp_path / k for k in ("a", "b", "off")}
    wts = {n: tmp_path / n for n in ("wa", "wb", "wb2", "woff", "gone")}
    for d in [*repos.values(), *wts.values()]:
        d.mkdir()
    monkeypatch.setattr(config, "MERGE_REPOS", {k: {"label": k, "path": str(p), "base": "main"}
                                                for k, p in repos.items()})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repos["a"]), str(repos["b"])))
    held = {str(repos["a"]): {"fa": [str(wts["wa"])]},
            str(repos["b"]): {"fb": [str(wts["wb"]), str(wts["wb2"])], "fg": [str(wts["gone"])]},
            str(repos["off"]): {"fo": [str(wts["woff"])]}}
    monkeypatch.setattr(codeview, "_branch_map", lambda p: held[p])
    listed = {n: livediff.WT(n, str(wts[n]), str(repos["a" if n == "wa" else "b"]), "main")
              for n in ("wa", "wb", "wb2")}
    monkeypatch.setattr(livediff, "worktrees", lambda: dict(listed))
    calls = []

    def fake(rows):
        rows = list(rows)
        calls.append(sorted(w.slug for w in rows))
        out = {"wa": livediff.Probe(wt=listed["wa"], n_all=1234, n_wt=5),
               "wb": livediff.Probe(wt=listed["wb"], err="base 없음"),
               "wb2": livediff.Probe(wt=listed["wb2"], n_all=0, n_wt=0)}
        return [out[w.slug] for w in rows]
    monkeypatch.setattr(livediff, "probe_all_cached", fake)
    code, got = codeview.held_counts_json({})
    assert code == 200 and calls == [["wa", "wb", "wb2"]]                    # 한 번, 허용목록 안 저장소만
    assert got == {os.path.realpath(wts["wa"]): " · 이 판 1,234개 · 미커밋 5개",
                   os.path.realpath(wts["wb"]): " · 조회 실패",
                   os.path.realpath(wts["wb2"]): " · 이 판 0개 · 미커밋 0개"}


def test_held_counts_route_serves_json(landing):
    """콘솔 갈래 — `/code` 갈래 앞이라 저장소 키로 읽히지 않고 JSON(`no-store`)이다."""
    path, _shas = landing
    with LiveConsole() as c:
        status, headers, body = c.request("GET", "/code/held-counts")
    assert status == 200, body[:300]
    assert headers["content-type"].startswith("application/json") and headers["cache-control"] == "no-store"
    assert json.loads(body) == codeview.held_counts_json({})[1]
    assert list(json.loads(body)) == [os.path.realpath(path)]


_HC_HARNESS = r"""
var calls = [];
function span(p){ return {p: p, textContent: '', getAttribute: function(k){ return k === 'data-lcount' ? this.p : null; }}; }
var spans = [span('/w/a'), span('/w/b'), span('/w/none')];
var land = {getAttribute: function(k){ return k === 'data-heldcounts' ? '/code/held-counts'
    : k === 'data-lcount-fail' ? FAIL : null; },
  querySelector: function(s){ return s === '[data-lcount]' ? spans[0] : null; },
  querySelectorAll: function(s){ return s === '[data-lcount]' ? spans : []; }};
global.window = {WD_BASE: '/wd'};
global.document = {querySelectorAll: function(s){ return s === '[data-heldcounts]' ? [land] : []; },
  dispatchEvent: function(){}};
global.location = {href: 'https://h/wd/code', pathname: '/wd/code', search: '', hash: ''};
global.history = {state: null, replaceState: function(){}};
global.URL = require('url').URL;
global.setTimeout = function(){}; global.setInterval = function(){};
"""


@pytest.mark.parametrize("reply", ["ok", "err", "500"])
def test_fetchpoll_js_fills_held_counts_once(reply):
    """쪽 스크립트 — `[data-heldcounts]` 를 앱 접두를 붙여 한 번 묻고 `[data-lcount]` 칸에 온 글을 넣는다. 답에 없는 칸은
    빈 채로 두고, 요청이 통째로 실패하면(끊김·5xx) 모든 칸에 서버와 같은 「조회 실패」 글(`data-lcount-fail`)을 넣는다."""
    import shutil
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    fetch = {"ok": "Promise.resolve({ok: true, json: function(){ return Promise.resolve("
                   "{'/w/a': ' · 이 판 1개 · 미커밋 0개', '/w/b': ' · 조회 실패'}); }})",
             "err": "Promise.reject(new Error('net'))",
             "500": "Promise.resolve({ok: false, json: function(){ return Promise.resolve(null); }})"}[reply]
    js = (f"var FAIL = {json.dumps(codeview.HELD_COUNT_FAIL)};\n" + _HC_HARNESS + f"global.fetch = function(u){{ calls.push(u); return {fetch}; }};\n"
          f"eval({json.dumps(ui.FETCHPOLL_JS)});\n"
          "setImmediate(function(){ console.log(JSON.stringify({calls: calls,"
          " text: spans.map(function(s){ return s.textContent; })})); });")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout.strip().splitlines()[-1])
    assert out["calls"] == ["/wd/code/held-counts"]
    want = ([" · 이 판 1개 · 미커밋 0개", " · 조회 실패", ""] if reply == "ok"
            else [codeview.HELD_COUNT_FAIL] * 3)
    assert out["text"] == want


def test_landing_row_memo_is_byte_identical(landing, monkeypatch):
    """브랜치 줄 기억(이슈 #20060 판 4) — 차가운 그리기·데운 그리기·기억 없이 그린 본문이 바이트로 같고, 데운 그리기는
    오랜 줄(8일 밖)을 다시 짓지 않는다. 최근 줄(픽스처 커밋 — 「방금」)은 늘 새로 짓는다."""
    path, _shas = landing
    for i in range(4):
        _dated_branch(path, f"old{i}", f"오랜 {i}", f"2020-01-0{i + 1}T00:00:00+09:00")
    real = codeview._branch_row
    built = []

    def counting(key, lead, r, *a, **k):
        built.append(r.name)
        return real(key, lead, r, *a, **k)
    monkeypatch.setattr(codeview, "_branch_row", counting)
    codeview._ROW_MEMO.clear()
    cold = codeview.handle("/code", {}).body
    n_cold, rebuilt_cold = len(built), list(built)
    built.clear()
    warm = codeview.handle("/code", {}).body
    rebuilt = list(built)
    assert len(codeview._ROW_MEMO[("edge", "", ("", "", ()))]) == 4          # 지난 그리기에 쓴 오랜 줄만
    monkeypatch.setattr(codeview, "_memo_row",
                        lambda old, fresh, key, lead, r, wt, now, **k: real(key, lead, r, wt, **k))
    plain = codeview.handle("/code", {}).body
    assert cold == warm == plain
    assert {f"old{i}" for i in range(4)} <= set(rebuilt_cold)
    assert n_cold > len(rebuilt) and not any(n.startswith("old") for n in rebuilt)
    assert rebuilt                                                           # 최근 줄은 기억하지 않는다


def test_row_memo_keeps_one_slot_per_request_prefix(landing, monkeypatch):
    """사외 길(접두 `/…/c/<id>`)과 바로 온 요청이 번갈아 와도 접두마다 제 칸이 있어 오랜 줄을 다시 짓지 않는다.
    저장소마다 칸은 최근 `ROW_MEMO_SLOTS` 개만 남는다."""
    path, _shas = landing
    _dated_branch(path, "old0", "오랜", "2020-01-01T00:00:00+09:00")
    real = codeview._branch_row
    built = []
    monkeypatch.setattr(codeview, "_branch_row",
                        lambda key, lead, r, *a, **k: built.append(r.name) or real(key, lead, r, *a, **k))
    import config as _config
    for base in ("", "/wd/c/abc", "", "/wd/c/abc"):
        monkeypatch.setattr(_config, "BASE_PATH", base)
        codeview.handle("/code", {})
    assert built.count("old0") == 2                                          # 접두마다 처음 한 번씩만
    for i in range(codeview.ROW_MEMO_SLOTS + 2):
        monkeypatch.setattr(_config, "BASE_PATH", f"/p{i}")
        codeview.handle("/code", {})
    slots = [k for k in codeview._ROW_MEMO if k[0] == "edge"]
    assert len(slots) == codeview.ROW_MEMO_SLOTS and slots[-1][1] == f"/p{codeview.ROW_MEMO_SLOTS + 1}"


def test_row_memo_key_carries_today_and_request_prefix(landing, monkeypatch):
    """오랜 줄도 날이 바뀌면(올해·지난해 표기) 다시 짓고, 사외 길 접두가 다르면 다시 짓는다."""
    path, _shas = landing
    _dated_branch(path, "old0", "오랜", "2020-01-01T00:00:00+09:00")
    real = codeview._branch_row
    built = []
    monkeypatch.setattr(codeview, "_branch_row",
                        lambda key, lead, r, *a, **k: built.append(r.name) or real(key, lead, r, *a, **k))
    codeview._ROW_MEMO.clear()
    codeview.handle("/code", {})
    built.clear()
    codeview.handle("/code", {})
    assert "old0" not in built
    day = datetime.datetime.now() + datetime.timedelta(days=1)
    monkeypatch.setattr(codeview, "_now", lambda: day)
    codeview.handle("/code", {})
    assert "old0" in built
    built.clear()
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    body = codeview.handle("/code", {}).body
    assert "old0" in built and 'href="/wd/code/edge/old0/changes"' in body


def test_commit_meta_asks_git_only_for_unknown_shas(landing, monkeypatch):
    """커밋 메타는 sha 마다 기억한다 — 아는 sha 는 git 을 다시 부르지 않고, 못 찾은 sha 는 기억하지 않는다."""
    path, (s1, s2) = landing
    spec = {"path": str(path)}
    codeview._META_MEMO.clear()
    real, calls = gitlog._run, []
    monkeypatch.setattr(gitlog, "_run", lambda p, *a, **k: calls.append(a) or real(p, *a, **k))
    ghost = "f" * 40
    first = codeview._commit_meta(spec, [s1, s2, ghost])
    assert set(first) == {s1, s2} and len(calls) == 1
    again = codeview._commit_meta(spec, [s1, s2])
    assert again == first and len(calls) == 1                                # git 0번
    codeview._commit_meta(spec, [s1, ghost])
    assert len(calls) == 2 and calls[-1][-2:] == (ghost, "--")               # 모르는 것만 묻는다
    codeview._META_MEMO.clear()
    monkeypatch.setattr(codeview, "_META_MEMO_MAX", 1)                      # 상한 — 오래 든 것부터 내보낸다
    assert set(codeview._commit_meta(spec, [s1, s2])) == {s1, s2}
    assert list(codeview._META_MEMO) == [s2]


def test_landing_probe_failure_marks_only_that_row(landing):
    """base(develop)가 이 저장소에 없다 — 워크트리 행만 「조회 실패」, 목록은 산다."""
    path, (s1, s2) = landing
    _dated_branch(path, "hot", "hottest", "2030-01-01T00:00:00+09:00")
    body = _filled(codeview.handle("/code", {}).body)
    assert "조회 실패" in _row_of(body, 'href="/code/edge/main/changes"')
    assert "조회 실패" not in _row_of(body, 'href="/code/edge/hot/changes"')
    assert "브랜치 목록 실패" not in body


# ── 탭(이슈 #717) ───────────────────────────────────────────────────────

def test_tabs_param_normalizes_dedupes_and_caps(repo, monkeypatch):
    monkeypatch.setattr(codeview, "TABS_MAX", 3)
    q = {"t": ["src/A.java", "doc/r.md", "src/A.java", "", "../etc/passwd", "notes.txt", "data/d.json"]}
    got = codeview._tabs_param(q)
    assert got == ["doc/r.md", "notes.txt", "data/d.json"]     # 중복 제거 + 오래된 것부터 잘림
    assert all(".." not in p for p in got)


def test_tabs_for_moves_current_path_to_the_end(repo):
    q = {"t": ["doc/r.md", "src/A.java"]}
    assert codeview._tabs_for(q, "doc/r.md") == ["src/A.java", "doc/r.md"]
    assert codeview._tabs_for(q, "notes.txt") == ["doc/r.md", "src/A.java", "notes.txt"]
    assert codeview._tabs_for({}, "notes.txt") == ["notes.txt"]


def test_tabs_drop_oldest_when_the_address_gets_too_long(repo, monkeypatch):
    monkeypatch.setattr(codeview, "TABS_URL_BUDGET", 60)
    long = ["a" * 40 + "/x.java", "b" * 40 + "/y.java", "c/z.java"]
    got = codeview._tabs_for({"t": long[:2]}, long[2])
    assert got == ["c/z.java"]                                  # 예산이 앞에서부터 떨군다


def test_url_carries_open_tabs_only_within_the_same_repo_and_ref(repo):
    codeview._set_tabctx("edge", "main", ["doc/r.md", "src/A.java"])
    try:
        u = codeview.url("edge", "main", "blob", "notes.txt")
        assert "t=doc%2Fr.md" in u and "t=src%2FA.java" in u
        assert "t=" not in codeview.url("edge", "feature/x", "blob", "notes.txt")   # 다른 ref
        assert "t=" not in codeview.url("claude", "main", "blob", "notes.txt")      # 다른 저장소
        assert "t=" not in codeview.url("edge", "main", "blob", "x", t="")          # 호출자 명시가 이긴다
    finally:
        codeview._set_tabctx()


def test_a_single_open_file_is_not_a_tab_session(repo):
    """탭이 하나뿐이면 주소가 **글자 하나까지** 종전과 같다 — `/code` 의 링크
    100여 곳을 한 번에 깨뜨리지 않는 유일한 형태다. 다른 파일로 가는 링크만
    현재 파일을 실어 나른다(그래야 그 파일이 둘째 탭으로 선다)."""
    codeview._set_tabctx("edge", "main", ["src/A.java"])
    try:
        # 실측(2026-09-21): `url()` 은 subpath 를 `quote(subpath)`(safe='/') 로 실어 `/` 를 안 바꾼다.
        assert codeview.url("edge", "main", "log", "src/A.java") == "/code/edge/main/log/src/A.java"
        assert codeview.url("edge", "main", "blob", "src/A.java") == "/code/edge/main/blob/src/A.java"
        assert "t=src%2FA.java" in codeview.url("edge", "main", "blob", "notes.txt")
    finally:
        codeview._set_tabctx()


def test_tab_context_is_reset_between_requests(repo):
    codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md"]})
    assert codeview._tabctx() == ("", "", ())        # 요청이 끝나면 비어 있다(스레드 재사용)


def test_blob_page_links_carry_the_tab_list(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md"]})
    assert r.code == 200
    assert "t=doc%2Fr.md" in r.body and "t=src%2FA.java" in r.body   # 머리 동작 줄·크럼 전부


def test_sha_ref_pages_carry_tabs_within_that_sha(repo):
    path, (s1, s2) = repo
    r = codeview.handle(f"/code/edge/{s1}/blob/src/A.java", {"t": ["doc/r.md"]})
    assert r.code == 200 and "t=doc%2Fr.md" in r.body     # 그 sha 안에서는 계속 실린다


# ── 탭 띠(이슈 #717 — 부품 3) ────────────────────────────────────────────

def test_tab_strip_shows_open_files_and_marks_the_current_one(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md", "notes.txt"]})
    assert 'class="codetabs"' in r.body
    assert r.body.count('<span class="codetab') == 3            # 세 장(`codetabs`·`codetab-n` 이 같이 걸리지 않게 여는 태그로 센다)
    assert 'class="codetab on"' in r.body                       # 현재 파일 표시
    assert ">A.java<" in r.body and ">r.md<" in r.body          # 라벨은 파일명


def test_tab_close_link_drops_only_that_path(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md", "notes.txt"]})
    # doc/r.md 를 닫으면 남은 둘만 실린 같은 파일 주소
    want = codeview.url("edge", "main", "blob", "src/A.java", t=["notes.txt", "src/A.java"])
    assert f'href="{ui.esc(want)}"' in r.body


def test_closing_the_current_tab_lands_on_the_last_remaining_one(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md"]})
    want = codeview.url("edge", "main", "blob", "doc/r.md", t=["doc/r.md"])
    assert f'href="{ui.esc(want)}"' in r.body


def test_closing_the_only_tab_lands_on_the_tree(repo):
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    want = codeview.url("edge", "main", "tree", t="")
    # 크럼이 이미 `/tree` 로 가는 링크를 갖고 있어 `href` 만 재면 띠 없이도 통과한다(fail-open) —
    # 닫기 링크 자체에 앵커한다.
    assert f'class="codetab-x" href="{ui.esc(want)}"' in r.body


def test_tree_and_changes_and_search_keep_the_tab_strip(repo):
    # `changes` 는 base ref 가 있어야 정상 본문이 선다. `repo` 픽스처에 base 가
    # 없어 「조회 실패」 로 떨어지면 띠도 레일도 없으니 **원인 없이 빨개진다** —
    # 그때는 `changes_wt` 픽스처(이 파일 2636행 근처)로 갈아라. 먼저 한 번
    # 눈으로 확인하고 고르라는 뜻이다: `codeview.handle("/code/edge/main/changes", {})`.
    for p in ("/code/edge/main/tree", "/code/edge/main/changes", "/code/edge/main"):
        r = codeview.handle(p, {"t": ["doc/r.md"]})
        assert 'class="codetabs"' in r.body, p
        assert 'class="codetab on"' not in r.body, p            # 파일 화면이 아니라 켜진 탭은 없다


def test_no_tab_strip_without_open_files(repo):
    assert 'class="codetabs"' not in codeview.handle("/code/edge/main/tree", {}).body


def test_panel_mode_has_no_tab_strip(repo):
    ui.set_chrome(False)
    try:
        r = codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md"]})
        assert 'class="codetabs"' not in r.body      # 남의 칸 안이다 — 셸 부품을 안 그린다
    finally:
        ui.set_chrome(True)


# ── 탭 닫기는 지금 화면에 남는다(수정 라운드 1 — spec §4.4) ────────────────

def test_tab_close_on_changes_keeps_the_base_query(repo):
    r = codeview.handle("/code/edge/main/changes", {"base": ["feature/x"], "t": ["doc/r.md", "notes.txt"]})
    assert r.code == 200 and "조회 실패" not in r.body
    want = codeview.url("edge", "main", "changes", t=["notes.txt"], base="feature/x")
    assert f'href="{ui.esc(want)}"' in r.body


def test_tab_close_on_search_keeps_the_query(repo):
    r = codeview.handle("/code/edge/main", {"q": ["getName"], "t": ["doc/r.md", "notes.txt"]})
    want = codeview.url("edge", "main", t=["notes.txt"], q="getName")
    assert f'href="{ui.esc(want)}"' in r.body


def test_tab_close_on_tree_keeps_the_subpath(repo):
    r = codeview.handle("/code/edge/main/tree/src", {"t": ["doc/r.md", "notes.txt"]})
    want = codeview.url("edge", "main", "tree", "src", t=["notes.txt"])
    assert f'href="{ui.esc(want)}"' in r.body


def test_tab_close_on_tree_with_one_tab_has_no_trailing_query(repo):
    r = codeview.handle("/code/edge/main/tree", {"t": ["doc/r.md"]})
    assert 'class="codetab-x" href="/code/edge/main/tree"' in r.body


# ── 최종 리뷰 I-2 — GET 폼은 히든 필드로 탭을 되싣는다 ─────────────────────

def test_forms_carry_open_tabs_as_hidden_fields(repo):
    """탭이 둘 이상 열려 있으면 GET 폼 제출도 `t=` 를 히든 필드로 실어야
    action 의 질의가 폼 필드로 통째로 바뀌어도 탭이 안 떨어진다."""
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"t": ["doc/r.md"]})
    assert ui.hidden("t", "doc/r.md") in r.body
    assert ui.hidden("t", "src/A.java") in r.body            # 지금 보는 파일도 탭이다

    r = codeview.handle("/code/edge/main", {"q": ["x"], "t": ["doc/r.md", "notes.txt"]})
    assert ui.hidden("t", "doc/r.md") in r.body               # 검색 폼(codefind)

    r = codeview.handle("/code/edge/main/changes", {"t": ["doc/r.md", "notes.txt"]})
    assert ui.hidden("t", "doc/r.md") in r.body                # 변경분 폼(basebar)


def test_forms_stay_byte_identical_with_one_tab(repo):
    """탭이 하나뿐이면(`url()` 의 단일 탭 예외와 같은 규율) 폼도 히든 `t=` 를
    안 싣는다 — 기존 폼 테스트가 문자 그대로 계속 통과해야 한다."""
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert 'name="t"' not in r.body


def test_pick_form_carries_open_tabs(repo):
    r = codeview.handle("/code/edge/main/pick/src/A.java", {"t": ["doc/r.md"], "s": ["getName"]})
    assert ui.hidden("t", "doc/r.md") in r.body


def test_diff_form_carries_open_tabs(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"t": ["doc/r.md"], "a": [s1], "b": [s3]})
    assert ui.hidden("t", "doc/r.md") in r.body


# ── 최종 리뷰 I-3 — 파일 화면에서 다른 탭을 닫아도 화면·상태가 남는다 ──────

def test_closing_another_tab_on_log_keeps_log_and_follow(repo):
    r = codeview.handle("/code/edge/main/log/src/A.java", {"t": ["doc/r.md"], "follow": ["1"]})
    want = codeview.url("edge", "main", "log", "src/A.java", t=["src/A.java"], follow="1")
    assert f'class="codetab-x" href="{ui.esc(want)}"' in r.body


def test_closing_another_tab_on_pick_keeps_pick_and_query(repo):
    r = codeview.handle("/code/edge/main/pick/src/A.java", {"t": ["doc/r.md"], "s": ["getName"]})
    want = codeview.url("edge", "main", "pick", "src/A.java", t=["src/A.java"], s="getName")
    assert f'class="codetab-x" href="{ui.esc(want)}"' in r.body


def test_closing_another_tab_on_diff_keeps_diff_and_shas(hist):
    path, (s1, s2, s3, s4) = hist
    r = codeview.handle("/code/edge/main/diff/src/A.java", {"t": ["doc/r.md"], "a": [s1], "b": [s3]})
    want = codeview.url("edge", "main", "diff", "src/A.java", t=["src/A.java"], a=s1, b=s3)
    assert f'class="codetab-x" href="{ui.esc(want)}"' in r.body


def test_rail_is_hidden_below_the_desktop_threshold():
    base = css_rule(ui.CSS, ".coderail")
    assert "display:none" in base                    # 기본은 안 보인다


def test_desktop_block_opens_the_rail_and_makes_room_for_it():
    block = ui.CSS.split("@media (min-width:1180px){", 1)[1]
    assert ".coderail{" in block and "display:block" in block
    assert "--tree:" in block
    assert "calc(var(--rail) + var(--tree) + var(--gut))" in block   # 본문을 두 칸 옆으로


def test_rail_does_not_ride_the_reading_column_rule():
    """본문 칼럼 규칙은 body 직계 중 레이아웃에 참여하는 것만 잡는다 —
    `aside` 가 제외 목록에 있어야 레일이 1200px 상한을 안 탄다."""
    rule = [r for r in ui.CSS.split("\n") if "body > *:not(nav)" in r][0]
    assert ":not(aside)" in rule


def test_code_shell_base_rules_precede_the_desktop_block():
    """`display:none` 기본 규칙이 1180px 블록 **앞**에 있어야 그 블록의 `display:block/flex` 가
    같은 특이도에서 순서로 이긴다 — 뒤에 두면 어느 폭에서도 안 보인다(2026-09-21 라이브 게이트 실측).
    `#codetray`(코멘트 바구니, 이슈 #746 판 2 Task 9)도 레일과 같은 문턱이다(판정 P9) — 브리프의
    CSS 덩이엔 켬/끔이 아예 없어(끝 한 덩이로만 붙는다), 끔은 이 앞쪽 코드 셸 블록에, 켬은 데스크톱
    블록 **안**에 따로 둔다. 하나만 있으면 폰에도 뜨거나 어느 폭에서도 안 보인다.

    fix round 1 I4 — 켬 규칙이 그 블록 **안**에 있는지는 `css.split(head, 1)[1]`(열린 뒤부터
    CSS 끝까지 41,269자 전부)로는 못 잰다: 켬 규칙을 그 블록 밖(예: CSS 끝 덩이, 미디어 조건
    없음 — 폰에서도 바구니가 뜬다)으로 옮기는 변이도 그 통짜 꼬리 안에 있어 초록이었다(리뷰
    실측). `helpers.media_block` 로 괄호 짝을 맞춰 블록 **본문만**(14,009자) 잘라 그 안에서만
    잰다 — test_keys.py 의 `test_rail_badge_rule_lives_in_the_1180_block` 과 같은 헬퍼(복사본
    아님). P18 대조로 같은 블록에 끔 규칙이 없다는 것도 함께 잰다."""
    desktop = ui.CSS.index("@media (min-width:1180px){")
    for sel in (".codetabs", ".coderail", ".dfold", ".railgrip", "#codetray"):
        assert ui.CSS.index("\n" + sel + "{display:none}") < desktop, sel
    block = media_block(ui.CSS, "@media (min-width:1180px){")
    assert "#codetray{display:block}" in block
    assert "#codetray{display:none}" not in block


def test_annot_serves_blame_bands_as_json_for_the_blob_view(repo):
    """블롭 화면의 줄 blame(#717 11차) — 줄마다 띠 HTML 목록(JSON), blame 페이지와 같은 띠.
    블롭 머리의 blame 링크가 `data-annot` 으로 그 주소를 문다."""
    path, _ = repo
    r = codeview.handle("/code/edge/main/annot/src/A.java", {})
    assert r.code == 200 and r.ctype == "application/json; charset=utf-8"
    bands = json.loads(r.body)["bands"]
    body = codeview.handle("/code/edge/main/blob/src/A.java", {}).body
    assert isinstance(bands, list) and len(bands) == body.count('class="l" id="L')
    assert bands[0].startswith('<a class="bl" href="/code/edge/main/diff/src/A.java?a=') and 'data-diff="' in bands[0]
    # 16회차: 이어지는 줄의 빈 띠도 그 커밋 판의 줄 자리(`data-o`)를 든다 — 어느 줄을 눌러도 그 줄 둘레 diff
    assert all(re.fullmatch(r'<span class="bl" data-o="\d*"></span>', b) or b.startswith('<a class="bl"')
               for b in bands)
    assert 'data-annot="/code/edge/main/annot/src/A.java"' in body and "_blband" in body   # 링크 + 띠 클릭 스크립트
    # blame 페이지도 같은 띠 생성기를 쓴다
    assert bands[0] in codeview.handle("/code/edge/main/blame/src/A.java", {}).body


# ── 줄 blame 16회차: 띠 글자·커밋 메시지·누른 줄 둘레 diff·Enter(#717 눈 게이트 12차 답) ──

def test_parse_blame_keeps_orig_line_and_summary():
    """원본 줄 번호(헤더 둘째 칸 = 그 커밋 판에서의 자리)와 커밋 제목이 튜플 **끝**에 붙는다 —
    앞 네 칸(sha·작성자·날짜·줄)의 자리는 그대로다."""
    sample = ("a" * 40 + " 7 1 2\nauthor 홍길동\nauthor-time 1781445811\nauthor-tz +0900\n"
              "summary 첫 커밋\nfilename f\n\tline one\n"
              + "a" * 40 + " 8 2\nauthor 홍길동\nauthor-time 1781445811\nauthor-tz +0900\n"
              "summary 첫 커밋\nfilename f\n\tline two\n")
    rows = codeview.parse_blame(sample)
    assert [r[3] for r in rows] == ["line one", "line two"]
    assert [(r[4], r[5]) for r in rows] == [("7", "첫 커밋"), ("8", "첫 커밋")]


def test_blame_band_shows_date_and_author_and_tips_sha_and_subject(hist):
    """띠 글자는 「날짜 작성자」뿐(sha 를 실으면 좁은 띠에서 날짜가 잘렸다). sha·커밋 제목은
    title 툴팁, 띠마다 `data-o`."""
    path, (s1, s2, s3, s4) = hist
    bands = json.loads(codeview.handle("/code/edge/main/annot/src/A2.java", {}).body)["bands"]
    head = bands[2]                                              # removeLocal 줄 — s3 의 첫 줄
    text = re.sub(r"<[^>]+>", "", head)
    assert re.fullmatch(r"\d\d-\d\d-\d\d \S.*", text) and s3[:7] not in text
    tip = re.search(r'title="([^"]*)"', head).group(1)
    assert tip.startswith(s3[:7] + " · ") and tip.endswith("\nthird adds removeLocal")
    assert 'data-o="3"' in head and bands[3] == '<span class="bl" data-o="4"></span>'   # s3 판의 3·4번 줄


def test_diff_window_keeps_the_target_neighbourhood_and_counts_the_rest():
    """새 파일 100줄짜리 diff 에서 50번 줄 둘레 위 3·아래 2 — 한복판을 자르면 그 자리의 줄
    번호로 덩어리 머리를 지어 붙이고, 남은 행 수를 위·아래로 따로 센다."""
    text = ("diff --git a/f b/f\nnew file mode 100644\n--- /dev/null\n+++ b/f\n@@ -0,0 +1,100 @@\n"
            + "".join(f"+line {i}\n" for i in range(1, 101)))
    head, body, tgt, above, below, total = codeview._diff_window(text, 50, 3, 2)
    assert head == ["diff --git a/f b/f", "new file mode 100644", "--- /dev/null", "+++ b/f"]
    assert body == ["@@ -0 +47 @@"] + [f"+line {i}" for i in range(47, 53)]
    assert body[tgt] == "+line 50" and (above, below, total) == (47, 48, 101)
    head, body, tgt, above, below, total = codeview._diff_window(text, 10 ** 6, 0, 0)   # 범위 밖 → 마지막 행
    assert body[tgt] == "+line 100" and below == 0
    assert codeview._diff_window("Binary files a/x and b/x differ\n", 3, 5, 5)[1:] == ([], -1, 0, 0, 0)


def test_diff_window_past_the_end_lands_on_the_last_b_side_row():
    """`at` 이 b 쪽 번호를 다 지나치면 표적은 **b 쪽 번호가 있는 마지막 행**이다 — diff 가 지운
    줄(`-`)이나 `\\ No newline` 으로 끝나도 거기 붙지 않는다(20회차 /code-review low). b 쪽 행이
    하나도 없으면(통째 삭제) 종전처럼 마지막 행."""
    text = "--- a/f\n+++ b/f\n@@ -1,3 +1,2 @@\n a\n b\n-c\n"
    head, body, tgt, above, below, total = codeview._diff_window(text, 10 ** 6, 0, 0)
    assert body[tgt] == " b" and below == 1
    text = "--- a/f\n+++ b/f\n@@ -1 +1 @@\n-a\n+b\n\\ No newline at end of file\n"
    head, body, tgt, above, below, total = codeview._diff_window(text, 10 ** 6, 0, 0)
    assert body[tgt] == "+b"
    text = "--- a/f\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
    head, body, tgt, above, below, total = codeview._diff_window(text, 10 ** 6, 0, 0)
    assert body[tgt] == "-b" and below == 0


def test_diff_window_crosses_hunk_boundary_verbatim():
    """창이 덩어리 경계를 넘으면 다음 덩어리 머리를 그대로 싣는다(틈이 보인다)."""
    text = ("--- a/f\n+++ b/f\n@@ -1,2 +1,3 @@ class A\n a\n+b\n c\n"
            "@@ -20,2 +21,3 @@ void m()\n x\n+y\n z\n")
    head, body, tgt, above, below, total = codeview._diff_window(text, 3, 0, 3)
    assert body[tgt] == " c" and body[0] == "@@ -2 +3 @@" and "@@ -20,2 +21,3 @@ void m()" in body


def test_blame_frag_at_focuses_around_the_line_with_commit_message(hist):
    """줄 blame 이 연 조각(`frag=1`+`at=`) — 누른 줄(.tgt) 둘레만, 위·아래 「더」(`data-more`),
    머리에 커밋 메시지. 같은 요청에서 `at` 만 빼면 종전 조각 그대로(목록의 「이 커밋 diff」)."""
    path, (s1, s2, s3, s4) = hist
    codeview.get_snap("edge", s3)
    q = {"a": [f"{s3}^"], "b": [s3], "frag": ["1"]}
    r = codeview.handle(f"/code/edge/{s3}/diff/src/A.java", {**q, "at": ["3"], "up": ["0"], "dn": ["0"]})
    assert r.code == 200 and r.body.startswith('<div class="diff-frag">')
    assert r.body.count('class="l tgt a"') == 1 and "removeLocal" in r.body and "other()" not in r.body
    assert '<div class="cmsg"><b>third adds removeLocal</b>' in r.body
    ups = re.findall(r'data-more="([^"]*)"', r.body)
    assert len(ups) == 2 and "up=30" in ui.esc(ups[0]) and "dn=30" in ups[1]
    assert "▲ 위로 3줄 더 · 남은 3줄" in r.body and "▼ 아래로 2줄 더 · 남은 2줄" in r.body
    # 17회차: 키보드 [ ] 가 고를 방향 — 링크마다 data-dir(위 up · 아래 dn), 순서는 ▲ 가 먼저
    assert re.findall(r'<a class="dmore" data-dir="(up|dn)"', r.body) == ["up", "dn"]
    plain = codeview.handle(f"/code/edge/{s3}/diff/src/A.java", q).body
    assert "cmsg" not in plain and "tgt" not in plain and "data-more" not in plain and "other()" in plain
    page = codeview.handle(f"/code/edge/{s3}/diff/src/A.java", {"a": [f"{s3}^"], "b": [s3], "at": ["3"]}).body
    assert 'class="l tgt' not in page and '<div class="cmsg">' not in page   # diff 화면 자체는 at 을 안 본다


def test_blame_scripts_enter_and_per_line_open_and_frag_rows_walk():
    """16·17회차 JS 계약(실행 그물은 r16·r17-capture): 커서 줄 Enter·어느 줄 띠든 그 줄 둘레
    diff(`at=`), 「더」 는 조각 갈아 끼우기. 걷는 줄은 17회차부터 파일 줄(`.code` 의 직계 `.l`) +
    줄 blame 이 연 조각의 행(덩어리 머리 `.h` 제외) — 16회차의 「↓ 는 조각을 건너뛴다」를 사용자 답으로
    뒤집었다. 하위 선택자(`.code .l`)는 여전히 안 된다(blame 페이지·목록 조각까지 줍는다). 찾기 거름·
    n/N·선택 확장의 블록·띠 끼우기는 파일 줄 전용으로 남는다. Enter 는 단축키 화면에도 적힌다."""
    import keys_page
    a = ui.ANNOT_JS
    assert "e.key==='Enter'" in a and "window._blopen(l)" in a and ":scope > .l.fcur" in a
    assert ":scope > .diff-frag" in a and "'code-caret'" in a and "'focusin'" in a
    b = ui.BLAME_JS
    assert "window._blopen=open" in b and "searchParams.set('at',o)" in b and "closest('[data-more]')" in b
    assert "closest('.l > .bl')" in b and "replaceWith" in b
    s = ui.BLOB_JS
    # 하위 선택자는 커서 표시 지우기 한 곳뿐(조각 행의 표시까지 지워야 한다)
    assert "closest('.code .l')" not in s and re.findall(r"'\.code \.l[^']*'", s) == ["'.code .l.fcur'"]
    # 걷는 줄 = 파일 줄 + 조각 행(.h 제외)
    assert "ROWS='.code > .l:not([hidden]), .code > .diff-frag .diff > .l:not(.h)'" in s
    assert "querySelectorAll(ROWS)" in s
    # 파일 줄 전용으로 남는 곳 — 찾기 거름 · n/N marks() · 선택 확장 lineEls · ANNOT_JS 띠 끼우기
    assert "querySelectorAll('.code > .l'),txt=[]" in s
    assert "v?'.code > .l:not([hidden])':'.code > .l[data-qhit]'" in s
    assert "querySelectorAll(':scope > .l')" in s
    # ANNOT_JS 띠 끼우기는 줄 id 로 찾고 직계 줄만 받는다(#954 — 구간마다 칠한다, 조각 행은 id 가 없다)
    assert "var l=document.getElementById('L'+n);" in a and "if(!l||l.parentNode!==code||B[n-1]==null)return;" in a
    assert any("커서 줄의 diff" in d for _k, d in keys_page.FIXED)
    for sel in (".code .bl", ".blame .bl"):                  # 두 곳이 같은 띠 — 폭·말줄임·빈 띠 높이 함께
        rule = css_rule(ui.CSS, sel)
        assert "17ch" in rule and "text-overflow:ellipsis" in rule and "min-height:1.55em" in rule, sel


def test_blame_keyboard_17th_round_contract():
    """17회차 JS 계약(실행 그물은 r17-capture) — 사용자 답 「키보드 친화적이면 좋겠어」 의 네 항목.
    전부 blame 이 켜져 있을 때만 먹고, 반복을 거르는 키는 키별로(공통 가드에 넣으면 길게 누른 키가
    기본 동작으로 떨어진다 — 10회차). BLOB_JS 는 여전히 fetch 를 안 한다(받기는 BLAME_JS 몫)."""
    import keys_page
    a, b, s = ui.ANNOT_JS, ui.BLAME_JS, ui.BLOB_JS
    # 배관 — BLOB_JS 가 커서 입구를, BLAME_JS 가 넓히기·닫기 입구를 window 에 건다
    assert "window._codeCaret={cur:curEl,own:own,row:isRow," in s and "fetch(" not in s
    assert "window._blmore=function(fr,dir)" in b and "a.dmore[data-dir=" in b and "window._blclose=close" in b
    assert "if(c&&o&&fr.querySelector('.l.fcur'))c.set(o);" in b          # 닫을 때 커서는 소유 줄로 먼저
    assert "if(nx&&nx.classList.contains('diff-frag')){close(nx);return true;}" in b
    # A — [ ] 넓히기 · Esc 닫기(선택 접기는 BLOB_JS 가 먼저 받는다)
    assert "k==='['||k===']'" in a and "window._blmore(fr,k===']'?'dn':'up')" in a
    assert "e.key==='Escape'" in a and "window._blclose(fr)" in a
    # B — 상태 줄은 mark() 의 code-line 으로 갱신, o 는 그 커밋 전체를 새 탭에
    assert "document.dispatchEvent(new Event('code-line'))" in s and "addEventListener('code-line'" in a
    assert "st.id='codecmt'" in a and "WDB+'/git/'+pn.split('/')[2]+'/'+s" in a.based("/watchdog")
    assert "k==='o'" in a and "window.open(u,'_blank','noopener')" in a and "KeyO:'o'" in a
    rule = css_rule(ui.CSS, ".codebar #codecmt")
    assert "text-overflow:ellipsis" in rule and "min-width:0" in rule and "display" not in rule
    # C — . , 커밋 경계(글자 있는 띠 a.bl 의 파일 줄)
    assert "k==='.'||k===','" in a and "ls[k].querySelector(':scope > a.bl')" in a
    # D — 조각 행 위의 e 는 소유 파일 줄로, 주소는 id 있는 줄만
    assert "if(ce&&isRow(ce))hashTo(own(ce));" in s and "if(!el||!el.id)return;" in s
    # 반복 거름은 키별 — 공통 가드엔 없다
    guard = a.split("document.addEventListener('keydown',function(e){", 1)[1].split("\n")[1]
    assert "repeat" not in guard
    fixed = " ".join(k + " " + d for k, d in keys_page.FIXED)
    for key in ("<kbd>[</kbd>", "<kbd>]</kbd>", "<kbd>o</kbd>", "<kbd>,</kbd>"):
        assert key in fixed, key
    assert any("커밋 경계" in d for _k, d in keys_page.FIXED) and any("diff 안의 행도" in d for _k, d in keys_page.FIXED)



def test_current_line_blame_hint_18th_round_contract(repo):
    """18회차 JS 계약(실행 그물은 r18-capture) — 사용자 답 「blame 켜지 않았을 땐 선택된 라인 우측에 커밋로그
    보여줄 수 있어? vscode 처럼.」. annot 는 구간마다 약속 하나(`need`, #954)를 켜기와 힌트가 같이 쓴다(받는 곳 한 곳, BLOB_JS 는
    여전히 fetch 금지). 페이지 로드엔 안 받는다 — 서버도 띠를 페이지에 미리 싣지 않는다. 힌트는 줄 DOM 이 아니라
    `.code` 의 절대 자식이고, 클릭·복사에서 빠진다."""
    import keys_page
    a, s = ui.ANNOT_JS, ui.BLOB_JS
    # A — 받기는 need() 한 곳, 켜기(on)도 그것을 쓴다. 힌트 쪽 실패는 조용히(거부 처리기 있음)
    assert a.count("fetch(") == 1 and "K[k]=fetch(u+" in a
    assert "Promise.all(ks.map(need)).then(function(){" in a
    assert "need(chunkOf(n)).then(function(){hint();},function(){});" in a
    assert "fetch(" not in s
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    assert "data-annot=" in r.body and 'class="bl"' not in r.body       # 띠는 켜거나 커서를 잡을 때 받는다
    # B — 줄 → 커밋 표는 배열에서(인덱스 = 줄-1), 띠 끼우기도 줄 id 로(`?f=` 화면은 남은 줄만 있다)
    assert "function lineNo(l){var m=/^L(\\d+)$/.exec(" in a and "B[d.from-1+i]=d.bands[i];T[d.from-1+i]=c;" in a
    assert "t.innerHTML=B[n-1]" in a and "document.getElementById('L'+n)" in a
    # C — 모양: `.code` 의 절대 자식(줄 DOM 에 안 끼운다), 줄 끝 x 는 BLOB_JS 입구 end(l)
    assert "hn.className='kblame'" in a and "code.appendChild(hn)" in a and "C().end(l)" in a
    assert "window._codeCaret={cur:curEl,own:own,row:isRow,\n    end:function(l){" in s
    rule = css_rule(ui.CSS, ".kblame")
    for decl in ("position:absolute", "pointer-events:none", "user-select:none", "white-space:nowrap",
                 "text-overflow:ellipsis", "font-style:italic"):
        assert decl in rule, decl
    assert "display" not in rule                                          # hidden 속성으로 숨긴다
    # D — 갱신: code-line(꺼져 있으면 힌트) · 찾기 거름 디바운스 뒤 · resize · `.code` 가로 스크롤 · b 켜고 끄기
    assert "if(code.classList.contains('annot'))status();hint();" in a      # 19회차: 켜져 있어도 힌트(새 뜻)
    assert "ht=setTimeout(function(){hint();more();},170)" in a
    assert "window.addEventListener('resize',function(){hint();more();})" in a
    assert "code.addEventListener('scroll',function(){hint();more();}" in a and "status();hint();" in a
    # E — o 는 blame 이 꺼져 있어도(힌트가 보일 때) 커서 줄의 커밋 전체를. 꺼진 상태 가드보다 앞이다.
    keys = a.split("document.addEventListener('keydown',function(e){", 1)[1]
    assert keys.index("if(k==='o'){") < keys.index("if(!on1)return;")
    assert "hn&&!hn.hidden&&T[lineNo(ol)-1]" in keys
    row = dict(keys_page.FIXED)["<kbd>o</kbd>"]
    assert "꺼져 있으면" in row and "커서 줄 오른쪽" in row


def _head_groups(body):
    """파일 머리 링크 줄(`.acts`)과 세 무리 — 보기 토글 · 다른 화면 · 파일 도구."""
    acts = re.search(r'<div class="acts">(.*?)</div>', body).group(1)
    seg, mid, tools = acts.split('<span class="agrp')
    return acts, seg, mid, tools


def _head_labels(part):
    return re.findall(r'>(?:<span class="msr" aria-hidden="true">[a-z_]+</span> )?([^<>]+)</a>', part)


def test_file_head_links_19th_round_groups(repo):
    """19회차(717.19 → 3 + 대화 카드 「무리 짓기」) — 파일 머리 링크 줄을 GitHub 파일 머리 꼴 세 무리로:
    왼쪽 보기 토글 [코드 | blame](md 는 [렌더 | 코드 | blame]) · 가운데 기록 · 문자열 기록 · 직전 diff ·
    오른쪽 원문 · 이 폴더 검색 · 편집↗. 지금 칸은 aria-current(보기 토글 true · 다른 화면 page).
    실행 그물(토글 눌림이 b 와 맞는지 · 폰 390 가로 넘침 · 아이콘 글자 샘)은 r19-capture."""
    codeview._BRANCH_MAP_CACHE.clear()
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"q": ["getName"]})
    acts, seg, mid, tools = _head_groups(r.body)
    assert " · " not in acts                                            # 무리 사이 틈이 가른다
    assert _head_labels(seg) == ["코드", "blame"]
    assert _head_labels(mid) == ["기록", "문자열 기록", "직전 diff"]   # #747 — 747.2 새 이름
    assert _head_labels(tools) == ["원문", "이 폴더 검색", "편집↗"]      # main 은 본 체크아웃 — 편집 링크가 있다
    assert 'data-view="code" aria-current="true">코드</a>' in seg
    assert ('data-view="blame" data-annot="/code/edge/main/annot/src/A.java" data-annot-ch="1000" '
            'title="줄마다 마지막 커밋">blame</a>' in seg)                                                     # 켜짐은 ANNOT_JS 가 맞춘다
    assert "pick/src/A.java?s=getName" in mid and "aria-current" not in mid
    for ic in ("history", "manage_search", "difference", "description", "folder_open", "edit"):
        assert f'<span class="msr" aria-hidden="true">{ic}</span>' in acts, ic
    assert 'target="_blank" rel="noopener" title="code-server 에서 열기">' in tools   # e 처럼 새 탭(라벨의 ↗)
    assert "(b)" not in acts and "(e)" not in acts                      # 단축키 title 은 스크립트가 붙인다
    # 하위 화면도 같은 머리 — 지금 칸이 눌린다(보기 토글은 blame 화면에서만)
    for act, want in (("log", "기록"), ("pick", "문자열 기록"), ("diff", "직전 diff")):
        _a, seg2, mid2, _t = _head_groups(codeview.handle(f"/code/edge/main/{act}/src/A.java", {}).body)
        assert "aria-current" not in seg2, act
        assert re.findall(r'aria-current="page"><span class="msr" aria-hidden="true">[a-z_]+</span> ([^<]+)</a>', mid2) == [want], act
    _a, seg3, mid3, _t = _head_groups(codeview.handle("/code/edge/main/blame/src/A.java", {}).body)
    assert 'title="줄마다 마지막 커밋" aria-current="true">blame</a>' in seg3 and "aria-current" not in mid3
    assert 'data-view="code">코드</a>' in seg3                         # 코드 칸은 파일 보기로 간다


# ── #747(#717 판 3) — git 네 화면의 이름과 꼴 ────────────────────────────────

def _card_titles(body):
    return re.findall(r'<span class="card-title">([^<]*)</span>', body)


def test_git_screens_747_titles_equal_head_labels(hist):
    """네 화면의 큰 제목(h1)·카드 제목이 파일 머리 손잡이 이름과 같다(합격선). 종전엔 history ·
    blame(카드 제목 없음) · 추적 · diff(카드 제목 없음)로 머리(기록 · blame · 변경 추적 · 직전 diff)와
    어긋났다."""
    path, (s1, s2, s3, s4) = hist
    for act, q, want in (("log", {}, "기록"), ("blame", {}, "blame"),
                         ("pick", {"s": ["removeLocal"]}, "문자열 기록"), ("pick", {}, "문자열 기록"),
                         ("diff", {}, "직전 diff")):
        body = codeview.handle(f"/code/edge/{s3}/{act}/src/A.java", q).body
        assert f"<h1>{want}</h1>" in body, act
        assert _card_titles(body) == [want], (act, q, _card_titles(body))
    # 너무 긴 검색어는 입력을 청하지 않고 그렇다고 말한다(리뷰 Minor)
    long_q = "x" * (codecache.Q_MAX + 1)
    assert "검색어가 너무 길다" in codeview.handle(f"/code/edge/{s3}/pick/src/A.java", {"s": [long_q]}).body
    # 머리 가운데 무리의 이름 셋이 그대로 네 화면 중 셋의 제목이다(blame 은 보기 토글 칸)
    _a, _seg, mid, _t = _head_groups(codeview.handle(f"/code/edge/{s3}/blob/src/A.java", {}).body)
    assert _head_labels(mid) == ["기록", "문자열 기록", "직전 diff"]
    for gone in ("history", "추적"):                                      # 종전 두 제목
        for act in ("log", "pick"):
            assert f"<h1>{gone}</h1>" not in codeview.handle(f"/code/edge/{s3}/{act}/src/A.java", {}).body


def test_git_screens_747_diff_title_and_head_only_for_default(hist):
    """「직전 diff」는 기본값(a·b 없음) 화면의 이름이다 — 다른 비교는 제목이 「diff」이고 머리의
    「직전 diff」가 안 켜진다(종전엔 어느 비교든 켜져 거짓말을 했다). 조각(frag=1)은 제목 줄이 없다
    — 행·띠 아래에 펼친 자리에 「diff」 제목이 끼면 군말이다."""
    path, (s1, s2, s3, s4) = hist
    base = f"/code/edge/{s3}/diff/src/A.java"
    body = codeview.handle(base, {}).body
    _a, _s, mid, _t = _head_groups(body)
    assert re.findall(r'aria-current="page"><span class="msr" aria-hidden="true">[a-z_]+</span> ([^<]+)</a>', mid) == ["직전 diff"]
    for q in ({"a": [s1]}, {"a": [f"{s3}^"], "b": [s3]}, {"b": [s2]}):
        body = codeview.handle(base, q).body
        _a, _s, mid, _t = _head_groups(body)
        assert "<h1>diff</h1>" in body and _card_titles(body) == ["diff"], q
        assert "aria-current" not in mid, q
    frag = codeview.handle(base, {"a": [f"{s3}^"], "b": [s3], "frag": ["1"]}).body
    assert frag.startswith('<div class="diff-frag"><div class="card">') and "card-title" not in frag
    # 기본 화면의 폼(a 칸이 직전 커밋 sha 로 차 있다)을 좌우·맥락만 바꿔 다시 내도 **같은 비교**다 —
    # 주소가 아니라 비교로 가른다(머지 전 리뷰 Important 1: 종전엔 「diff」로 바뀌고 켜짐이 꺼졌다).
    for q in ({"a": [s2]}, {"a": [s2], "side": ["1"], "u": ["10"]}):
        body = codeview.handle(base, q).body
        _a, _s, mid, _t = _head_groups(body)
        assert "<h1>직전 diff</h1>" in body and _card_titles(body) == ["직전 diff"], q
        assert re.findall(r'aria-current="page"><span class="msr" aria-hidden="true">[a-z_]+</span> ([^<]+)</a>', mid) == ["직전 diff"], q
        assert "기본값: 직전 커밋 대비" in body and f"/git/edge/{s3}" in body, q      # 「커밋 전체」는 이 파일을 바꾼 커밋
    # 경고 상자 갈래(직전 커밋이 없다 — 리네임 뒤 이름)도 같은 카드 꼴이다(리뷰 Minor)
    body = codeview.handle("/code/edge/main/diff/src/A2.java", {}).body
    assert "직전 커밋이 없다" in body and _card_titles(body) == ["직전 diff"]


def test_git_screens_747_same_order_input_head_guide_body(hist):
    """네 화면의 조작이 같은 자리·같은 순서다: [입력 줄(문자열 기록·diff) — 카드 위] → [카드 머리] →
    [안내 줄 = 옵션 칩 · 안내 문장] → 본문. 「옛 이름까지」 칩은 기록·문자열 기록 모두 안내 줄
    맨 앞이다(종전: 기록은 안내 문장 앞 링크, 문자열 기록은 폼 아래 카드 밖 문장 끝 링크)."""
    path, (s1, s2, s3, s4) = hist
    guide = re.compile(r'<div class="card(?: blame)?"><div class="card-head"><span class="card-title">[^<]+</span>'
                       r'(?:<span class="pill[^"]*"[^>]*>[^<]*</span>)?</div><p class="meta cguide">')
    for act, q in (("log", {}), ("blame", {}), ("pick", {"s": ["removeLocal"]}), ("pick", {}), ("diff", {})):
        body = codeview.handle(f"/code/edge/{s3}/{act}/src/A.java", q).body
        m = guide.search(body)
        assert m, (act, q)
        form = body.find('<form class="codebar')
        if act in ("pick", "diff"):
            assert 0 <= form < m.start(), act                           # 입력 줄은 카드 위
        else:
            assert form == -1 or form > m.start(), act
        if act in ("log", "pick"):
            assert body[m.end():].startswith('<a class="chip'), act     # 옵션 칩이 안내 줄 맨 앞
            assert body[m.end():].split("</a>", 1)[0].endswith(">옛 이름까지"), act
    # blame — 체크박스는 여전히 `.code` 의 앞 형제(폰의 `:checked ~ .code` 가 먹는다)
    body = codeview.handle(f"/code/edge/{s3}/blame/src/A.java", {}).body
    # (#760 G5-6 — 라벨은 칩이고 글자가 켜짐·꺼짐으로 갈린다. 체크박스 → 라벨 → `.code` 순서는 그대로)
    assert re.search(r'</p><input type="checkbox" class="tgl" id="blametog"><label class="fh chip" for="blametog">'
                     r'<span class="fh-off">커밋 띠 보기</span><span class="fh-on">커밋 띠 끄기</span>'
                     r'</label><div class="code">', body)
    # diff — 입력 한 줄(a → b · 좌우 · 맥락 · 「비교」), 단추는 돋보기가 아니다
    body = codeview.handle(f"/code/edge/{s3}/diff/src/A.java", {}).body
    form = re.search(r'<form class="codebar diffbar".*?</form>', body).group(0)
    assert form.index('name="a"') < form.index('class="arrow"') < form.index('name="b"') \
        < form.index('name="side"') < form.index('name="u"') < form.index(">비교</button>")
    assert re.search(r'class="[^"]*\bmsr\b[^"]*"[^>]*>\s*search\b', form) is None          # 속성이 붙어도 걸린다(#1116)


def test_git_screens_747_css_blame_bands_default_on_desktop_diffbar_one_line():
    """blame 띠 기본 표시는 기본 숨김 **뒤**의 폭 블록이어야 먹는다(같은 특이도) —
    앞에 두면 조용히 진다. 문턱은 폰 분기점 701px 이다(#760 G5-5 — 1180 이던 때 1024·
    가로 844 에서 띠가 없었다). diff 폼 한 줄은 전역 width:100% 를 `.diffbar` 가 되돌려야 선다."""
    css = ui.CSS
    base = css.index(".blame .bl{display:none")
    # 뒤에 `\n}` 를 더 요구하지 않는다 — #780 리뷰로 이 블록에 `.blame>.tgl{display:none}`
    # 규칙이 하나 더 들어와(유령 tab-stop 방지, tests/test_kbd_repairs.py 가 그 규칙
    # 자체를 잰다) 더 이상 `.blame>.fh{display:none}` 바로 뒤에서 블록이 안 닫힌다.
    on = css.index("@media (min-width:701px){\n  .blame .bl{display:inline-block}\n  .blame>.fh{display:none}")
    assert base < on
    assert ".diffbar input[type=text]{flex:1 1 14ch;width:auto;" in css
    assert ".diffbar select{flex:none;width:auto;" in css
    assert ".cguide{display:flex;" in css
    # 문자열 기록 입력 줄 = diff 입력 줄 높이(독립 확인이 7px 차를 잡았다 — 전역 form input 의 margin-top)
    assert ".pickbar input[type=search]{margin-top:0}" in css


def test_file_head_19th_round_md_groups(repo):
    """md 의 보기 토글은 [렌더 | 코드 | blame] — 하위 화면에서도 같다(확장자로 가른다)."""
    path, _ = repo
    _commit(path, "md19", **{"doc/m.md": "# 제목\n\n본문\n"})
    for u, q, cur in (("blob", {}, "render"), ("blob", {"v": ["src"]}, "code"), ("log", {}, None)):
        _a, seg, _m, _t = _head_groups(codeview.handle(f"/code/edge/main/{u}/doc/m.md", q).body)
        assert _head_labels(seg) == ["렌더", "코드", "blame"], (u, q)
        got = re.findall(r'data-view="([a-z]+)"(?: data-annot="[^"]+" title="[^"]+")? aria-current', seg)
        assert got == ([cur] if cur else []), (u, q, got)


def test_19th_round_js_contract():
    """19회차 JS 계약(실행 그물은 r19-capture). A 힌트는 blame 이 켜져 있어도 · B 보기 토글 눌림은
    `.code.annot` 을 따라 on()/off() 가 맞추고 「코드」 칸은 켜져 있으면 끈다 · C 찾기 칸 Esc 의 170ms
    되돌리기는 그 사이 mark() 가 없었을 때만."""
    a, s = ui.ANNOT_JS, ui.BLOB_JS
    # A
    assert "var l=C()&&C().cur(),n=l&&!l.hidden?lineNo(l):0" in a and "?null:C()" not in a
    assert "if(code.classList.contains('annot'))status();hint();" in a
    # B
    assert "var cv=document.querySelector('.acts a[data-view=\"code\"]');" in a
    assert "code.classList.remove('annot');pressed();" in a and "code.classList.add('annot');pressed();" in a
    assert ("if(cv)cv.addEventListener('click',function(e){e.preventDefault();"
            "if(code.classList.contains('annot'))off();});") in a
    assert "a.title='줄마다 마지막 커밋 켜기·끄기 (b)';" in a and "a.title='code-server 에서 커서 줄로 열기 (e)';" in s
    assert "편집↗" not in a + s + ui.CSS                               # 링크 없는 ref 엔 그 글자가 없어야 한다
    for sel, decls in ((".acts", ("display:flex", "flex-wrap:wrap")),
                       (".acts .seg a[aria-current]", ("background:var(--accent)", "color:var(--accent-ink)")),
                       (".acts .tools", ("margin-left:auto",))):
        rule = css_rule(ui.CSS, sel)
        for d in decls:
            assert d in rule, (sel, d)
    # C
    assert "function mark(el,center){\n    mseq++;" in s
    assert "var at=mseq;" in s and "setTimeout(function(){if(mseq!==at)return;setCaret(keep,firstCol(keep),false);" in s


# ── 작업 트리 보기(이슈 #746 판 2) ──────────────────────────────────────

def test_worktree_blob_reads_the_disk_not_the_snapshot(changes_wt):
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert "본문 고침" in body                                  # 미커밋 수정이 보인다
    assert 'class="wtstate"' in body and "작업 트리" in body
    # P1b — 미커밋 파일은 캐럿 커밋 힌트 재료(`data-annot`)가 아예 없다(ANNOT_JS 가
    # `a[data-annot]` 를 못 찾으면 켜기·힌트 전부 죽는다). 대조: **같은 wt 모드**라도
    # 미커밋이 아닌 src/a.py 는 종전대로 data-annot 이 선다 — wt 모드 자체가 아니라
    # 그 파일의 미커밋 여부가 가른다.
    assert 'data-annot="' not in body
    assert 'title="커밋 기준 — 미커밋 줄은 빠진다"' in body
    unmod = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert 'data-annot="' in unmod and 'title="줄마다 마지막 커밋"' in unmod


def test_worktree_md_render_links_reach_new_files(changes_wt):
    """작업 트리 모드 md 렌더(이슈 #20402) — 스냅샷에 없는 미추적 새 파일도 행선지다. 「커밋본 보기」(`wt=0`)의 원문
    모드 접힌 렌더는 그 뜻(`wt=0`)을 링크에 싣는다."""
    repo, work = changes_wt
    # 헬퍼 `_commit` 은 `add -A` 라 미추적 파일까지 커밋한다 — 새 파일은 커밋 뒤에 만든다.
    _commit(work, "링크 커밋", **{"doc/r.md": "[키프](../src/keep.py) [새](../fresh.txt)\n"})
    (work / "fresh.txt").write_text("커밋 뒤에 만든 것\n")
    (work / "doc/r.md").write_text("# 제목\n\n[새](../fresh.txt) [키프](../src/keep.py)\n")
    body = re.sub(r'\?t=[^"]*', "", codeview.handle("/code/edge/feat/blob/doc/r.md", {}).body)
    assert 'class="card wtcode wtmd mdread"' in body
    assert '<a href="/code/edge/feat/blob/fresh.txt">새</a>' in body
    assert '<a href="/code/edge/feat/blob/src/keep.py">키프</a>' in body
    snap = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"], "wt": ["0"]}).body
    assert 'href="/code/edge/feat/blob/src/keep.py?wt=0' in snap
    assert "[새](../fresh.txt)" in snap and "/code/edge/feat/blob/fresh.txt" not in snap   # 커밋본엔 새 파일이 없다


def test_commit_view_escape_hatch_shows_the_snapshot(changes_wt):
    # 대조 — 평소(?wt= 없음)엔 wtstate 가 선다. 이 대조가 없으면 아래 부재 단언은
    # wtstate 를 영영 안 그려도(구현 전) 거저 통과한다(fail-open).
    wt_body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert "본문 고침" in wt_body and 'class="wtstate"' in wt_body
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"], "wt": ["0"]}).body
    assert "본문 고침" not in body and 'class="wtstate"' not in body
    assert "작업 트리 보기" in body


def test_sha_ref_and_main_checkout_never_enter_worktree_mode(changes_wt):
    repo, work = changes_wt
    # 대조 — feat 는(sha 도 main 도 아니면) wtstate 가 선다.
    assert 'class="wtstate"' in codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    sha = _g(repo, "rev-parse", "feat")
    assert 'class="wtstate"' not in codeview.handle(f"/code/edge/{sha}/blob/src/a.py", {}).body
    # main 은 저장소 자신(본 체크아웃)에 걸려 있다 — 결정 이력: 본 체크아웃은 뺀다
    assert 'class="wtstate"' not in codeview.handle("/code/edge/main/blob/src/a.py", {}).body


def test_untracked_new_file_opens_only_in_worktree_mode(changes_wt):
    r = codeview.handle("/code/edge/feat/blob/new.txt", {})
    assert r.code == 200 and "새로 만든 것" in r.body
    # P19 — 어느 커밋에도 없는 파일은 기록·blame·문자열 기록·diff 링크가 없다(전부 404).
    # 대조 — 같은 wt 모드라도 **커밋된** 파일(src/a.py)엔 넷 다 선다.
    assert 'data-view="blame"' not in r.body and 'title="이 파일을 바꾼 커밋"' not in r.body
    tracked = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert 'data-view="blame"' in tracked and 'title="이 파일을 바꾼 커밋"' in tracked
    assert codeview.handle("/code/edge/feat/blob/new.txt", {"wt": ["0"]}).code == 404
    assert codeview.handle("/code/edge/feat/log/new.txt", {}).code == 404   # 이력은 커밋 기준


def test_bad_path_on_a_worktree_branch_calls_no_engine(changes_wt, monkeypatch):
    """M7(재리뷰) — 형식이 잘못된 경로는 `_wt_pair`(브랜치맵·`livediff.changes` 등
    git 여러 번)를 부르기 전에 걸러야 한다(모듈 머리말 "규칙 밖이면 git 도 rg 도
    안 부른다"). `feat` 는 워크트리가 붙어 그 함정이 실제로 걸리는 자리다."""
    repo, work = changes_wt
    sha = _g(repo, "rev-parse", "feat")
    codeview.get_snap("edge", sha)         # 스냅샷은 만들어져 있고(첫 호출) —
    _forbid_engine(monkeypatch)            # 경로 검사 뒤에는 git·rg 호출이 없어야 한다
    for bad in ("../x", "a%00b", "src/../../x"):
        r = codeview.handle(f"/code/edge/feat/blob/{bad}", {})
        assert r.code == 404, bad


def test_main_checkout_blob_skips_worktree_list_entirely(changes_wt, monkeypatch):
    """M6(재리뷰) — 본 체크아웃 제외가 `_live_wt`(→ 캐시 없는 `livediff.worktrees()`,
    `git worktree list`)보다 먼저 서야 한다 — 안 그러면 가장 자주 여는 ref 가
    요청마다 그 서브프로세스를 문다. 대조 — 워크트리가 붙은 `feat` 는 여전히 부른다."""
    calls = []
    real = livediff.worktrees

    def counted():
        calls.append(1)
        return real()
    monkeypatch.setattr(livediff, "worktrees", counted)
    r = codeview.handle("/code/edge/main/blob/src/a.py", {})
    assert r.code == 200 and not calls
    r2 = codeview.handle("/code/edge/feat/blob/src/a.py", {})
    assert r2.code == 200 and calls                       # 대조 — feat 는 부른다


def test_worktree_raw_over_cap_gets_413_not_silently_truncated_bytes(changes_wt, monkeypatch):
    """P8(재재리뷰) — 미커밋 파일이 **raw 자신의 예산**(`livediff.RAW_MAX_BYTES`,
    `/live` 의 raw 상한과 같은 값 — blob 화면 예산 `CODE_VIEW_MAX_BYTES` 가 아니다)
    을 넘으면 raw 가 잘린 바이트를 원문인 척 200 으로 내지 않는다. 대조 —
    커밋본(`?wt=0`)엔 이 상한이 없다(`read_blob` 이 전체를 읽는다) — 같은 파일인데도
    그쪽은 200 이다."""
    repo, work = changes_wt
    monkeypatch.setattr(livediff, "RAW_MAX_BYTES", 10)
    (work / "doc/r.md").write_text("본문 고침 — 이제 10바이트보다 훨씬 더 길다\n")
    r = codeview.handle("/code/edge/feat/raw/doc/r.md", {})
    assert r.code == 413 and r.ctype == "text/plain; charset=utf-8" and b"10 B" in r.body
    commit_view = codeview.handle("/code/edge/feat/raw/doc/r.md", {"wt": ["0"]})
    assert commit_view.code == 200 and len(commit_view.body) > 10


def test_truncated_new_file_never_advertises_a_dead_raw_link(changes_wt, monkeypatch):
    """I4+M9 — 신규(어느 커밋에도 없는) 파일이 **raw 자신의 예산**(`livediff.
    RAW_MAX_BYTES`)까지 넘으면, blob 의 잘림 카드도 raw 의 413 안내도 "전체를
    받는 길"을 알려주지 않는다 — 그 길(raw·`?wt=0`) 자체가 이 파일엔 없다(전부
    404). 대조 — 커밋본이 있는(신규 아닌) 잘린 파일은 「커밋본 raw 로 전체」
    링크가 선다(?wt=0 이 실제로 200 을 낸다). 두 예산(blob 화면 표시용·raw
    다운로드용)을 **둘 다** 줄인다 — 파일 크기가 blob 예산만 넘으면(raw 예산은
    안 넘으면) raw 자신은 여전히 전체를 낼 수 있어 이 경로("길이 없다")가 아니다
    (아래 `test_uncommitted_image_between_the_view_cap_and_the_raw_cap_still_links`
    가 그 경로를 잰다)."""
    repo, work = changes_wt
    monkeypatch.setattr(codeview, "CODE_VIEW_MAX_BYTES", 10)
    monkeypatch.setattr(livediff, "RAW_MAX_BYTES", 10)
    (work / "huge.txt").write_text("신규 파일인데 10바이트보다 훨씬 길다\n")
    body = codeview.handle("/code/edge/feat/blob/huge.txt", {}).body
    assert "잘림" in body
    assert "raw 로 전체" not in body and "커밋본 raw 로 전체" not in body
    assert "먼저 커밋하라" in body
    raw = codeview.handle("/code/edge/feat/raw/huge.txt", {})
    assert raw.code == 413 and b"?wt=0" not in raw.body
    assert "먼저 커밋하라".encode() in raw.body
    # 대조 — 커밋본이 있는 doc/r.md 는 「커밋본 raw 로 전체」 링크가 서고 실제로 200 이다.
    (work / "doc/r.md").write_text("본문 고침 — 이제 10바이트보다 훨씬 더 길다\n")
    tracked_body = codeview.handle("/code/edge/feat/blob/doc/r.md", {}).body
    assert "커밋본 raw 로 전체" in tracked_body
    commit_raw = codeview.handle("/code/edge/feat/raw/doc/r.md", {"wt": ["0"]})
    assert commit_raw.code == 200


def test_uncommitted_image_between_the_view_cap_and_the_raw_cap_still_links(changes_wt, monkeypatch):
    """I4+M9 잔여(P8 재재리뷰) — blob 화면 예산(`CODE_VIEW_MAX_BYTES`)과 raw 예산
    (`livediff.RAW_MAX_BYTES`)은 다른 값이다. 파일이 **blob 예산만** 넘고 raw
    예산은 안 넘으면 `<img src=raw>` 링크가 여전히 서고 raw 는 200 이다(잘린
    바이트가 아니라 진짜 전체를 낸다). raw 예산까지 넘으면 그 링크가 사라지고
    raw 는 413 이다."""
    repo, work = changes_wt
    monkeypatch.setattr(codeview, "CODE_VIEW_MAX_BYTES", 10)     # blob 표시 예산 — 아주 작다
    monkeypatch.setattr(livediff, "RAW_MAX_BYTES", 200)          # raw 다운로드 예산 — 더 크다

    (work / "pic.png").write_bytes(b"P" * 100)                   # 10 < 100 <= 200
    body = codeview.handle("/code/edge/feat/blob/pic.png", {}).body
    assert 'src="/code/edge/feat/raw/pic.png' in body            # <img> 링크가 선다
    assert "잘림" in body and "raw 로 전체" in body                # blob 예산은 넘었지만 raw 로는 받을 수 있다
    assert "먼저 커밋하라" not in body
    raw = codeview.handle("/code/edge/feat/raw/pic.png", {})
    assert raw.code == 200 and raw.body == b"P" * 100             # 잘리지 않은 전체

    (work / "toobig.png").write_bytes(b"P" * 500)                # 500 > 200
    big_body = codeview.handle("/code/edge/feat/blob/toobig.png", {}).body
    assert 'src="/code/edge/feat/raw/toobig.png' not in big_body  # 413 날 주소를 <img> 로 안 심는다
    assert "500" in big_body                                      # 크기는 말한다
    big_raw = codeview.handle("/code/edge/feat/raw/toobig.png", {})
    assert big_raw.code == 413


def test_gitignored_file_is_never_read_from_the_worktree(changes_wt):
    repo, work = changes_wt
    (work / ".gitignore").write_text(".env\n")
    (work / ".env").write_text("SECRET=1\n")
    # 대조(M12 재리뷰) — **같은 모양**(둘 다 미추적·둘 다 새 파일)의 gitignore
    # 밖 파일은 정상 열린다. 대조를 추적 중인 파일(doc/r.md)로 두면 "신규·미추적
    # 이라서" 와 "gitignore 라서" 가 뒤섞인다 — 갈리는 축을 gitignore 하나로
    # 좁히려면 대조도 미추적이어야 한다. 이 대조가 없으면 아래 404 단언은
    # 라우팅이 통째로 죽어도 거저 통과한다.
    (work / "visible.txt").write_text("안 가려진 파일\n")
    ok = codeview.handle("/code/edge/feat/blob/visible.txt", {})
    assert ok.code == 200 and "안 가려진 파일" in ok.body
    # 재리뷰 Important 3 — wtdiff 도 같은 대조: gitignore 밖의 새 파일은 diff 조각이 정상 뜬다.
    ok_wt = codeview.handle("/code/edge/feat/wtdiff/visible.txt", {"frag": ["1"], "at": ["1"]})
    assert ok_wt.code == 200
    for action in ("blob", "raw", "wtdiff"):
        r = codeview.handle(f"/code/edge/feat/{action}/.env", {})
        assert r.code == 404 and b"SECRET" not in (r.body if isinstance(r.body, bytes) else r.body.encode())
    # wtdiff 는 페이지 말고 조각(`frag=1&at=1`)으로도 새지 않아야 한다 — 손잡이가 여는 모양이다.
    frag = codeview.handle("/code/edge/feat/wtdiff/.env", {"frag": ["1"], "at": ["1"]})
    assert frag.code == 404 and "SECRET" not in frag.body


def test_wt_view_failure_falls_back_visibly_not_silently(changes_wt, monkeypatch):
    """I3(재리뷰) — `_wt_view` 가 실패하면(git 오류 등) 스냅샷으로 물러나되, **말
    없이** 물러나지 않는다(P19 개정). 대조 — 실패 전엔 wtstate chip 이 선다."""
    before = codeview.handle("/code/edge/feat/blob/doc/r.md", {})
    assert 'class="wtstate"' in before.body

    def boom(*a, **k):
        raise RuntimeError("가상 git 오류")
    monkeypatch.setattr(livediff, "changes", boom)
    r = codeview.handle("/code/edge/feat/blob/doc/r.md", {})
    assert r.code == 200
    # 전체 페이지 에러(`_page` 의 `<div class="card">조회 실패: …</div>` 한 장)가
    # 아니다 — 레일·머리 등 화면 골격이 그대로 선다.
    assert 'class="coderail"' in r.body and 'class="crumbs"' in r.body
    assert "작업 트리 조회 실패" in r.body and "커밋본" in r.body
    assert "가상 git 오류" in r.body
    assert "본문 고침" not in r.body                     # 스냅샷(=커밋 시점)으로 물러났다
    assert 'id="L1"' in r.body                          # 빈 페이지가 아니다


def test_new_file_404_mentions_the_wt_lookup_failure_reason(changes_wt, monkeypatch):
    """I3 잔여(재리뷰) — `_dispatch_file` 의 새 파일 관문이 `_wt_pair` 의 `wt_err`
    를 받고도 버렸다 — `livediff.changes` 가 실패하면 스냅샷에 없는 경로가 맨
    "그 ref 에 없는 경로" 404 였다(신규 파일인지조차 못 가린 이유를 안 말했다).
    대조 — 실패 전엔 새 파일이 정상 200 이다."""
    ok = codeview.handle("/code/edge/feat/blob/new.txt", {})
    assert ok.code == 200 and "새로 만든 것" in ok.body

    def boom(*a, **k):
        raise RuntimeError("가상 git 오류")
    monkeypatch.setattr(livediff, "changes", boom)
    r = codeview.handle("/code/edge/feat/blob/new.txt", {})
    assert r.code == 404
    assert "가상 git 오류" in r.body
    assert "작업 트리 조회" in r.body


def test_wt_file_fp_failure_keeps_disk_content_and_mode_only_drops_the_chip(changes_wt, monkeypatch):
    """M11(재재리뷰로 판정 정정) — `_wt_file_fp` 만 실패하면(예: `git rev-parse HEAD`
    오류) `_wt_view` 는 이미 성공해 디스크 내용을 들고 있다 — "커밋본으로 물러났다"
    는 거짓이다. 디스크 내용 + 모드 표시는 그대로 두고 `.wtstate`(자동 갱신 chip)
    만 빼며, "작업 트리 지문 조회 실패 — 자동 갱신 안 됨: <사유>" 한 줄을 낸다.

    실제 git 호출(`gitlog._git`)을 `rev-parse HEAD` 패턴만 골라 실패시킨다 —
    `codeview._wt_file_fp` 를 통째로 바꿔치기하면 그 함수 자신의 로직을 안
    거치므로 "그 함수가 실패했을 때" 를 검증하지 못한다."""
    real_git = gitlog._git

    def guard(repo_path, *args):
        if args == ("rev-parse", "HEAD"):
            raise gitlog.GitError("가상 rev-parse 실패")
        return real_git(repo_path, *args)
    monkeypatch.setattr(gitlog, "_git", guard)
    r = codeview.handle("/code/edge/feat/blob/doc/r.md", {})
    assert r.code == 200
    assert 'class="coderail"' in r.body and 'class="crumbs"' in r.body   # 전체 페이지 에러가 아니다
    assert "본문 고침" in r.body                            # 디스크 내용은 그대로다("커밋본" 아님)
    assert "작업 트리" in r.body                             # 모드 표시도 그대로다
    assert 'class="wtstate"' not in r.body                  # 자동 갱신 chip 만 뺀다
    assert "작업 트리 지문 조회 실패 — 자동 갱신 안 됨" in r.body
    assert "가상 rev-parse 실패" in r.body
    # "커밋본으로 물러났다" 는 옛 문구(오판정)가 없다 — 「커밋본 보기」 링크(tail,
    # 정상)는 남아 있으므로 "커밋본" 단독이 아니라 옛 문장 전체로 없음을 잰다.
    assert "작업 트리 조회 실패 — 커밋본:" not in r.body


def test_html_preview_labels_uncommitted_as_committed_and_omits_for_new_files(changes_wt):
    """P26 — `preview` 라우트는 스냅샷만 읽는다(작업 트리 모드를 모른다). 미커밋
    html 은 미리보기가 옛 커밋본임을 이름표로 밝히고, 신규 html 은 그 라우트가
    스냅샷에 없어 404 라 iframe 자체를 안 심는다."""
    repo, work = changes_wt
    (work / "page.html").write_text("<html><body>v1</body></html>\n")
    _g(work, "add", "page.html")
    _g(work, "commit", "-q", "-m", "html 추가")
    (work / "page.html").write_text("<html><body>v2 — 미커밋</body></html>\n")
    body = codeview.handle("/code/edge/feat/blob/page.html", {}).body
    assert "미리보기는 커밋본 기준" in body
    assert 'class="htmlprev"' in body               # iframe 은 여전히 심는다(옛 것이라도 보인다)

    (work / "new.html").write_text("<html><body>새 파일</body></html>\n")
    new_r = codeview.handle("/code/edge/feat/blob/new.html", {})
    assert new_r.code == 200
    assert 'class="htmlprev"' not in new_r.body       # 404 날 iframe 을 안 심는다
    assert "/code/edge/feat/preview/new.html" not in new_r.body   # 그 주소 자체를 안 싣는다


def test_websquare_screen_preview_button_labels_uncommitted_and_omits_for_new_screens(changes_wt):
    """P26 확장 — `screen_preview`(화면 미리보기 단추)의 주소는 **스냅샷 `sha` 고정**
    이다(작업 트리를 모른다 — html 미리보기와 같은 사정). 미커밋 화면 xml 은
    "커밋본 기준" 이름표를 달고, 신규 화면은 그 주소가 스냅샷에 없어(서버 404)
    단추 자체가 없다."""
    repo, work = changes_wt
    screen = '<w2:screen xmlns:w2="http://www.jbizware.com/websquare"><w2:body></w2:body></w2:screen>\n'
    p = work / "webapp-manager/src/main/resources/ui/WebContent/x/s.xml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(screen)
    _g(work, "add", "webapp-manager/src/main/resources/ui/WebContent/x/s.xml")
    _g(work, "commit", "-q", "-m", "화면 추가")
    _unpack("feat")
    url = "/code/edge/feat/blob/webapp-manager/src/main/resources/ui/WebContent/x/s.xml"
    # 대조 — 아직 미커밋 수정이 없을 땐(커밋 그대로) 단추는 서되 이름표는 없다.
    clean_body = codeview.handle(url, {}).body
    assert 'id="wsqprevbtn"' in clean_body and "미리보기는 커밋본 기준" not in clean_body

    p.write_text(screen.replace("<w2:body>", '<w2:body class="v2">'))   # 미커밋 수정
    body = codeview.handle(url, {}).body
    assert 'id="wsqprevbtn"' in body
    assert "미리보기는 커밋본 기준" in body

    new_p = work / "webapp-manager/src/main/resources/ui/WebContent/x/new_s.xml"
    new_p.write_text(screen)
    new_url = "/code/edge/feat/blob/webapp-manager/src/main/resources/ui/WebContent/x/new_s.xml"
    new_body = codeview.handle(new_url, {}).body
    assert 'id="wsqprevbtn"' not in new_body


def test_screen_preview_data_src_follows_relay():
    """이슈 #20059 판 1 — 화면 미리보기 단추의 `data-src` 는 사내는 `:8100/p/…`(바이트 그대로),
    사외 길(중계) 요청은 접두가 붙은 관제소 `/screen/…` 이다(표는 서버가 붙인다 — 단추엔 없다)."""
    spec = {"key": "edge"}
    sub = "x/s.xml"
    path = codeview.PREVIEW_DOC_PREFIX + sub
    text = '<w2:screen xmlns:w2="http://www.jbizware.com/websquare"></w2:screen>'
    tail = (f"edge/abc123/{codeview.PREVIEW_HOST_PAGE}"
            f"?{codeview.PREVIEW_SCREEN_PARAM}={urllib.parse.quote('/' + sub, safe='')}")
    inner = codeview.screen_preview(spec, "abc123", path, text)
    assert f'data-src=":{config.PREVIEW_PORT}/p/{tail}"' in inner
    config.set_request_base("/watchdog/c/alice", "https://h")
    try:
        outer = codeview.screen_preview(spec, "abc123", path, text)
    finally:
        config.set_request_base(None)
    assert f'data-src="/watchdog/c/alice/screen/{tail}"' in outer
    assert ":8100" not in outer.split("<script>")[0]
    # 지운 뒤엔 사내 꼴로 돌아오고 바이트가 같다.
    assert codeview.screen_preview(spec, "abc123", path, text) == inner


def test_screenprev_js_has_both_src_branches():
    """`data-src` 가 `/` 로 시작하면(사외 `/screen/…`) 그대로, `:` 로 시작하면(사내) 호스트를 앞에 붙인다."""
    js = ui.SCREENPREV_JS
    assert "charAt(0)==='/'" in js
    assert "location.hostname" in js


def test_symlink_leaving_the_worktree_is_reported_not_read(changes_wt, tmp_path):
    repo, work = changes_wt
    outside = tmp_path / "outside.txt"
    outside.write_text("밖의 비밀\n")
    (work / "link.txt").symlink_to(outside)
    # 대조 — 같은 워크트리의 다른 미커밋 파일은 정상 열린다(라우팅이 통째로
    # 죽어서 거저 통과하는 게 아니라는 확인).
    ok = codeview.handle("/code/edge/feat/blob/doc/r.md", {})
    assert ok.code == 200 and "본문 고침" in ok.body
    body = codeview.handle("/code/edge/feat/blob/link.txt", {}).body
    assert "밖의 비밀" not in body and "작업 트리에서 못 읽었다" in body
    # I4 — 스냅샷에도 없는 경로(신규·미추적)라 「커밋본 보기」 도 404 다 — 안 내야 한다.
    assert "커밋본 보기" not in body
    # 재리뷰 Important 3 — wtdiff 는 `_load_work`(디스크 직접 읽기)를 안 타고 git 서브
    # 프로세스만 거친다(`livediff._diff_text`) — 그 경로로도 대상 내용이 새지 않는지 페이지·
    # 조각 둘 다 확인한다. `link.txt` 자체는 변경 집합 안(신규·미추적)이라 200 은 정상이다.
    wt_page = codeview.handle("/code/edge/feat/wtdiff/link.txt", {})
    assert "밖의 비밀" not in wt_page.body
    wt_frag = codeview.handle("/code/edge/feat/wtdiff/link.txt", {"frag": ["1"], "at": ["1"]})
    assert "밖의 비밀" not in wt_frag.body


def test_symlink_inside_the_worktree_shows_link_text_not_target_content(changes_wt):
    """P25(이슈 #746 I1 재리뷰) — 안(같은 워크트리)을 가리키는 심링크는 대상을
    따라가지 않는다. `.gitignore` 된 파일을 가리키면 `git status` 는 심링크
    자신만 미추적으로 찍어 gitignore 관문이 심링크 하나로 우회될 뻔했다."""
    repo, work = changes_wt
    (work / ".gitignore").write_text(".env\n")
    (work / ".env").write_text("SECRET=1\n")
    (work / "link.txt").symlink_to(".env")
    body = codeview.handle("/code/edge/feat/blob/link.txt", {}).body
    assert "SECRET" not in body and ".env" in body
    raw = codeview.handle("/code/edge/feat/raw/link.txt", {})
    assert raw.code == 200 and raw.body == b".env"
    # 재리뷰 Important 3 — wtdiff(git 서브프로세스만 거친다)도 대상 내용을 안 새긴다.
    wt_page = codeview.handle("/code/edge/feat/wtdiff/link.txt", {})
    assert "SECRET" not in wt_page.body
    wt_frag = codeview.handle("/code/edge/feat/wtdiff/link.txt", {"frag": ["1"], "at": ["1"]})
    assert "SECRET" not in wt_frag.body


def test_symlink_fingerprint_does_not_follow_the_target(changes_wt):
    """P25 — `_wt_file_fp` 는 심링크 자신을 `lstat` 한다. 대상(`.env`) 을 고쳐도
    지문이 흔들리면 "방금 갱신" 이 대상 파일의 변경까지 광고하는 것과 같다."""
    repo, work = changes_wt
    (work / ".gitignore").write_text(".env\n")
    (work / ".env").write_text("SECRET=1\n")
    (work / "link.txt").symlink_to(".env")
    wt = livediff.worktrees()["feat-wt"]
    fp1 = codeview._wt_file_fp(wt, "link.txt")
    (work / ".env").write_text("SECRET=이제 훨씬 더 길어진 값이다\n")
    fp2 = codeview._wt_file_fp(wt, "link.txt")
    assert fp1 == fp2


def test_committed_symlink_repointed_to_an_ignored_file_is_not_read(changes_wt):
    """I1 — 이미 커밋된 심링크가 미커밋으로(`M`) 다른 대상을 가리키게 바뀌어도
    같은 관문이 걸려야 한다(신규·미추적 갈래만 걸리는 게 아니다)."""
    repo, work = changes_wt
    (work / "link.txt").symlink_to("src/keep.py")
    _g(work, "add", "link.txt")
    _g(work, "commit", "-q", "-m", "링크 추가")
    (work / ".gitignore").write_text(".env\n")
    (work / ".env").write_text("SECRET=1\n")
    os.remove(work / "link.txt")
    (work / "link.txt").symlink_to(".env")
    body = codeview.handle("/code/edge/feat/blob/link.txt", {}).body
    assert "SECRET" not in body and ".env" in body


def test_symlink_target_with_non_utf8_bytes_does_not_break_blob_or_raw(changes_wt):
    """회귀(fix round 1, Important) — `os.readlink(str).encode()` 는 대상 글자가
    UTF-8 이 아니면 `UnicodeEncodeError` 를 던져 `except OSError` 를 피해 간다 —
    blob·raw 둘 다 「조회 실패」 전체 페이지로 떨어졌다. `os.readlink(bytes)` 로
    고친다(livediff 쪽과 같은 수정)."""
    repo, work = changes_wt
    os.symlink(b"\xb0\xa1.txt", str(work / "bad.txt"))   # 끊긴 링크 · 대상 글자가 UTF-8 이 아니다
    body = codeview.handle("/code/edge/feat/blob/bad.txt", {}).body
    assert "조회 실패" not in body
    raw = codeview.handle("/code/edge/feat/raw/bad.txt", {})
    assert raw.code == 200


def test_deleted_in_worktree_says_so_instead_of_an_empty_page(changes_wt):
    repo, work = changes_wt
    (work / "src/keep.py").unlink()
    body = codeview.handle("/code/edge/feat/blob/src/keep.py", {}).body
    assert "작업 트리에서 지웠다" in body and "커밋본 보기" in body
    # P14(재리뷰로 명확화) — 이 화면(gone)은 WT_JS 를 안 달아 「방금 갱신」 광고만
    # 안 낸다. 모드 표시·커밋본 링크는 **머리에도** 선다(`_wt_gone` 자신의 alert
    # 카드 링크와는 별개 — 그 카드는 "작업 트리에서 지웠다" 라는 title 자체에
    # "작업 트리" 문자열이 이미 있어 단순 부분 문자열 검사로는 머리의 것과 안
    # 갈린다. 「커밋본 보기」 가 **두 번**(머리 + alert 카드) 서는 것으로 가른다).
    assert 'class="wtstate"' not in body
    assert body.count("커밋본 보기") == 2
    assert ui.WT_JS not in body                            # Task 7 — chip 이 없으니 갱신기도 없다
    clean = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert 'class="wtstate"' in clean and ui.WT_JS in clean


def test_csv_image_binary_keep_mode_and_commit_link_but_no_freshness_chip(changes_wt):
    """M8(P14 재리뷰로 명확화) — csv·이미지·이진 화면은 `.wtstate`(방금 갱신 광고)
    만 뺀다. 「작업 트리」 모드 표시와 「커밋본 보기」 링크는 그대로 선다 — 단
    스냅샷에 있는(=신규 아닌) 파일에 한한다(신규는 I4 가 그 링크를 뺀다, 아래 대조)."""
    repo, work = changes_wt
    (work / "data.csv").write_text("h1,h2\n1,2\n")
    _g(work, "add", "data.csv")
    _g(work, "commit", "-q", "-m", "csv 추가")
    (work / "data.csv").write_text("h1,h2\n1,2\n3,4\n")     # 커밋 뒤 다시 미커밋 수정
    for path in ("data.csv", "img/logo.png"):
        body = codeview.handle(f"/code/edge/feat/blob/{path}", {}).body
        assert 'class="wtstate"' not in body, path
        assert '작업 트리' in body, path
        assert '커밋본 보기' in body, path
        assert ui.WT_JS not in body, path                  # Task 7 — chip 없는 화면은 갱신기도 없다
    # 대조(I4) — 커밋본이 없는 신규 csv 는 그 링크가 없다(있으면 404).
    (work / "new.csv").write_text("a,b\n1,2\n")
    new_body = codeview.handle("/code/edge/feat/blob/new.csv", {}).body
    assert '작업 트리' in new_body and '커밋본 보기' not in new_body
    # 양성 대조(P18) — 같은 wt 모드의 code 화면은 WT_JS 를 그대로 받는다.
    assert ui.WT_JS in codeview.handle("/code/edge/feat/blob/src/a.py", {}).body


def test_staged_rename_old_path_says_moved_and_links_to_the_new_path(changes_wt):
    """I2 — `git mv` 로 미커밋 이름변경을 하면 옛 경로는 porcelain 의 키가 아니다
    (`c.orig` 로만 남는다). 옛 경로가 "깨끗한 스냅샷 파일" 처럼 보이면 안 된다 —
    이제는 디스크에 없는 이름이다."""
    repo, work = changes_wt
    _g(work, "mv", "src/a.py", "src/renamed.py")
    body = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert "작업 트리에서 옮겼다" in body
    assert 'href="/code/edge/feat/blob/src/renamed.py' in body    # 옮긴 파일 보기(닫는 따옴표 없음 — url() 이 t= 를 싣는다)
    assert "커밋본 보기" in body                                    # 스냅샷엔 옛 이름이 있다(신규 아님)
    # 새 경로는 평범하게(디스크에서) 열린다 — 이름만 바뀌었지 내용은 그대로다.
    # (raw 로 확인한다 — blob 은 pygments 가 "def a" 를 토큰마다 <span> 으로
    # 쪼개 붙어 있는 문자열로는 안 남는다.)
    moved = codeview.handle("/code/edge/feat/blob/src/renamed.py", {})
    assert moved.code == 200 and 'id="L2"' in moved.body
    raw = codeview.handle("/code/edge/feat/raw/src/renamed.py", {})
    assert raw.code == 200 and raw.body == b"def a():\n    return 2\n"
    # 레일은 옛 경로를 깨끗한 파일처럼 두지 않는다(이름변경 표식이 선다).
    rail = _rail_of(codeview.handle("/code/edge/feat/blob/src/renamed.py", {}).body)
    row = _file_row(rail, "src/a.py")
    assert "이름변경" in row
    # I2 잔여(재리뷰) — 옛 경로의 raw 는 지운 파일과 같은 대접(404)을 받는다 —
    # 스냅샷(커밋 시점 이름) 바이트를 그대로 내면 "지금도 이 이름으로 있다"는 거짓이다.
    old_raw = codeview.handle("/code/edge/feat/raw/src/a.py", {})
    assert old_raw.code == 404
    assert "src/renamed.py" in old_raw.body


def test_moved_old_path_raw_behaves_like_a_deleted_paths_raw(changes_wt):
    """I2 잔여(재리뷰) — 이름변경 옛 경로의 raw 404 가 워크트리 삭제와 **같은 모양**
    (사유가 있는 404, 몸통에 없음)인지 대조로 잰다."""
    repo, work = changes_wt
    _g(work, "mv", "src/a.py", "src/renamed.py")
    moved_raw = codeview.handle("/code/edge/feat/raw/src/a.py", {})
    (work / "src/keep.py").unlink()
    deleted_raw = codeview.handle("/code/edge/feat/raw/src/keep.py", {})
    assert moved_raw.code == 404 == deleted_raw.code
    assert isinstance(moved_raw.body, str) and isinstance(deleted_raw.body, str)


def _rail_of(body):
    # 브리프 원안은 `body.index("</aside>")` 를 0 부터 다시 찾아 **드로어**
    # (`<aside class="drawer">`, 모든 화면 쉘에 실리는 메뉴)의 닫는 태그를 집는다
    # — 코드레일보다 앞서 열고 앞서 닫혀서 슬라이스가 거꾸로 뒤집힌다(빈 문자열,
    # 실측 — deviation). 코드레일 자신의 시작부터 다시 찾는다.
    i = body.index('<aside class="coderail">')
    return body[i:body.index("</aside>", i)]


def _file_row(rail, full):
    i = rail.index(f'title="{full}"')
    return rail[rail.rfind("<a ", 0, i):rail.index("</a>", i)]


def test_rail_lists_the_untracked_new_file_with_pill_and_dot(changes_wt):
    rail = _rail_of(codeview.handle("/code/edge/feat/blob/src/a.py", {}).body)
    row = _file_row(rail, "new.txt")
    # 닫는 따옴표를 안 붙인다 — 다른 파일로 가는 링크엔 열린 탭(`t=src%2Fa.py`)이 실린다(url() 계약)
    assert 'href="/code/edge/feat/blob/new.txt' in row
    assert "새 파일</span>" in row and 'class="wdot"' in row
    # 대조(M12 재리뷰) — 깨끗한 파일(src/keep.py, 이 판에서 안 건드림)의 행엔
    # `.wdot` 이 없다. 이 대조가 없으면 위 존재 단언은 모든 행에 점을 찍어도
    # (구현이 아무 파일이나 `.wdot` 을 붙여도) 거저 통과한다.
    clean_row = _file_row(rail, "src/keep.py")
    assert 'class="wdot"' not in clean_row


# ── 바뀐 줄 표식·작업 트리 diff 조각(이슈 #746 판 2 — Task 5) ────────────────

def test_diff_marks_follow_the_gutter_rules():
    text = ("diff --git a/x b/x\n--- a/x\n+++ b/x\n"
            "@@ -1,4 +1,5 @@\n a\n-b\n+B\n c\n+new\n d\n"
            "@@ -10,3 +11,2 @@\n j\n-k\n l\n")
    kinds, dels, heads = codeview._diff_marks(text)
    assert kinds == {2: "wmod", 4: "wadd"}
    assert dels == {12}
    assert heads == [2, 4, 12]


def test_wt_marks_darken_only_uncommitted_lines():
    base = "@@ -1 +1,3 @@\n a\n+c1\n+u1\n"          # 갈림점 대비: 2·3 추가
    head = "@@ -1,2 +1,3 @@\n a\n c1\n+u1\n"        # HEAD 대비: 3 만 미커밋
    cls, heads = codeview._wt_marks(base, head)
    assert cls == {2: "wadd", 3: "wadd wunc"} and heads == [2]


def test_worktree_blob_marks_lines_and_links_the_hunk(changes_wt):
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert '<div class="l wmod wunc" id="L3">' in body
    assert 'data-diff="/code/edge/feat/wtdiff/doc/r.md?' in body and "at=3" in body


def test_committed_only_change_is_marked_light(changes_wt):
    body = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert '<div class="l wmod" id="L2">' in body


def test_marks_survive_the_search_highlight(changes_wt):
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"], "q": ["고침"]}).body
    assert '<div class="l wmod wunc" id="L3" data-qhit="1">' in body


def test_wtdiff_fragment_is_a_diff_frag_around_the_line(changes_wt):
    r = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {"frag": ["1"], "at": ["3"]})
    # 낱말 강조(words=True)가 바뀐 낱말만 <mark> 로 감싼다 — 「본문 고침」 한 덩어리로는 안 나온다
    assert r.code == 200 and r.body.startswith('<div class="diff-frag">') and "고침</mark>" in r.body


def test_wtdiff_refuses_paths_outside_the_change_set(changes_wt):
    r = codeview.handle("/code/edge/feat/wtdiff/src/keep.py", {"frag": ["1"], "at": ["1"]})
    assert r.code == 404 and r.body.startswith('<div class="diff-frag">')
    # P18 — 부재만으로는 못 믿는다: 같은 브랜치의 변경 집합 **안**(doc/r.md)은
    # 같은 조각 모양으로 200 이 뜨는 것까지 같은 테스트에서 본다.
    ok = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {"frag": ["1"], "at": ["3"]})
    assert ok.code == 200 and ok.body.startswith('<div class="diff-frag">')


def test_deletion_past_file_end_marks_the_last_line_wdelend(changes_wt):
    """편집 손잡이 규칙의 세 번째 갈래(추가 없이 지우기만) — 지운 자리가 파일 끝
    **뒤**(더 이상 실체 줄이 없는 자리)면 마지막 남은 줄의 밑변에 `wdelend` 로
    옮겨 단다(그 줄 HTML 이 없는 자리에 표식을 못 그리므로)."""
    repo, work = changes_wt
    (work / "doc/r.md").write_text("# 제목\n\n")     # 미커밋: 마지막 줄(본문)을 통째로 지운다
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert '<div class="l wdelend wunc" id="L2">' in body


def test_wtdiff_full_page_reflects_disk_size_and_has_no_refresh_chip(changes_wt):
    """P27 — `_file_page` 가 받은 `wtv` 를 `_rail`·`blob_head` 에 넘긴다. 미커밋
    파일의 크기는 스냅샷이 아니라 디스크에서 재고(`_load_work`), 자동 갱신
    광고(`.wtstate`)는 이 diff 페이지엔 안 선다(코드 카드가 없어 wt.js 가 붙을
    자리가 없다)."""
    repo, work = changes_wt
    body = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {}).body
    assert 'class="wtstate"' not in body
    disk_size = len((work / "doc/r.md").read_bytes())
    assert f'{disk_size:,} B' in body
    assert "고침" in body


def test_gone_file_links_to_its_change_in_this_branch(changes_wt):
    """`_wt_gone` — 못 읽은 파일이라도 이 판의 변경 집합 안이면(지움도 diff 다)
    `wtdiff` 로 가는 「이 판의 변경」 링크를 남긴다."""
    repo, work = changes_wt
    (work / "src/keep.py").unlink()
    body = codeview.handle("/code/edge/feat/blob/src/keep.py", {}).body
    assert "작업 트리에서 지웠다" in body
    assert 'href="/code/edge/feat/wtdiff/src/keep.py"' in body and "이 판의 변경" in body


# ── 재리뷰 fix round 1(이슈 #746 판 2, Task 5) — Important 1·2·4·5·6 ────────

def test_json_reformat_disables_marks_and_shows_a_note(changes_wt):
    """Important 1(P28) — json 은 `sort_keys=True, indent=2` 로 다시 그려 화면 줄과 git diff
    가 준 원문 줄이 어긋날 수 있다. 재포맷이 원문을 실제로 바꿨으면 띠를 아예 안 켜고
    그 사실을 안내한다 — 엉뚱한 줄에 「미커밋」 을 다는 것보다 안전하다."""
    repo, work = changes_wt
    (work / "cfg.json").write_text('{\n  "b": 1,\n  "a": 2\n}\n')
    _g(work, "add", "cfg.json")
    _g(work, "commit", "-q", "-m", "cfg 추가")
    (work / "cfg.json").write_text('{\n  "b": 1,\n  "a": 3\n}\n')      # 미커밋: a 를 3 으로
    body = codeview.handle("/code/edge/feat/blob/cfg.json", {}).body
    assert "바뀐 줄 표식 없음" in body
    assert 'class="l w' not in body        # 띠 표식 전무 — 엉뚱한 줄에 앉지 않는다
    # 대조(P18) — 재포맷 없는 파일(src/a.py, 커밋된 변경 하나)은 여전히 정상 표식이 선다.
    other = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert '<div class="l wmod" id="L2">' in other


def test_new_file_wtdiff_page_omits_dead_links_committed_file_keeps_them(changes_wt):
    """Important 2 — `_file_page` 가 `wtv` 를 받고도 `is_new` 를 안 넘겨, 스냅샷에 없는
    경로(신규·미추적)의 wtdiff 전체 페이지에 404 로 이어지는 다섯 링크(기록·blame·문자열
    기록·직전 diff·「커밋본 보기」)가 섰다(Task 4 가 P19/I4 로 닫은 결함 부류)."""
    body = codeview.handle("/code/edge/feat/wtdiff/new.txt", {}).body
    assert "커밋본 보기" not in body
    assert 'data-view="blame"' not in body and "이 파일을 바꾼 커밋" not in body
    assert "문자열 기록" not in body and "직전 diff" not in body
    # 대조(P18) — 스냅샷에 있는(신규 아닌) 파일의 wtdiff 페이지는 넷 다 정상으로 선다.
    other = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {}).body
    assert "커밋본 보기" in other
    assert 'data-view="blame"' in other and "이 파일을 바꾼 커밋" in other
    assert "문자열 기록" in other and "직전 diff" in other


def test_truncated_body_drops_marks_past_the_cut_instead_of_relocating_them(changes_wt, monkeypatch):
    """Important 4(P29) — `nlines` 는 잘린 자리일 뿐 파일의 끝이 아닐 수 있다. 잘렸을 땐
    화면 밖 표식을 마지막 보이는 줄로 몰지 않고 버린다 — 안 그러면 안 바뀐 마지막 줄이
    「미커밋」 으로 거짓말한다(탐침 재현: 예산 10 B, 실제 변경은 원문 3번째 줄인데 2번째
    줄에 몰렸었다)."""
    monkeypatch.setattr(codeview, "CODE_VIEW_MAX_BYTES", 10)
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert '<div class="l" id="L2">' in body     # 잘린 뒤 마지막으로 보이는 줄 — 표식이 없다
    assert 'class="l w' not in body               # 어느 줄에도 엉뚱하게 몰린 표식이 없다
    assert "잘림" in body                          # 잘린 사실 자체는 여전히 알린다
    # 대조(P18) — 예산을 되돌리면(안 잘리면) 같은 파일이 정상 표식(L3 wmod wunc)을 낸다.
    monkeypatch.setattr(codeview, "CODE_VIEW_MAX_BYTES", 2 * 1024 * 1024)
    full = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert '<div class="l wmod wunc" id="L3">' in full


def test_wt_lines_diff_failure_is_visible_not_silent(changes_wt, monkeypatch):
    """Important 5(P30) — `_wt_lines` 가 `GitError` 를 말없이 삼키면 머리는 「작업 트리 ·
    미커밋」 이라 말하는데 줄엔 표식이 하나도 없어 "바뀐 줄이 없다" 는 거짓으로 읽힌다.
    이 모듈은 조회 실패를 눈에 보이게 말하는 규칙이 이미 있다(P19 개정과 같은 결)."""
    def boom(wt, ch, c):
        raise gitlog.GitError("가상 표식 조회 오류")
    with monkeypatch.context() as mp:
        mp.setattr(livediff, "_diff_text", boom)
        body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert "바뀐 줄 표식 조회 실패" in body and "가상 표식 조회 오류" in body
    assert 'id="L1"' in body            # 코드 카드는 그대로 선다 — 전체 페이지 에러가 아니다
    # 대조(P18) — 정상일 땐(원래 함수로 복원) 그 안내가 없다.
    ok = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert "바뀐 줄 표식 조회 실패" not in ok


def test_wtdiff_frag_without_at_is_still_fragment_shaped(changes_wt):
    """Minor 2(전역 제약 위반으로 격상, P31) — `frag=1` 이면서 `at` 이 없거나 0 이면
    `render_wtdiff` 가 창 갈래(`at > 0`)를 벗어나 그대로 `_file_page`(문서 전체)로
    떨어졌다. 조각 요청은 `at` 값과 무관하게 늘 조각 모양이어야 한다(`render_diff` 의
    `_diff_out` 과 같은 계약 — 받는 쪽이 `template.innerHTML` 에 문서를 통째로 삼킨다)."""
    r = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {"frag": ["1"]})
    assert r.code == 200 and r.body.startswith('<div class="diff-frag">')
    assert "<!doctype" not in r.body.lower()
    r0 = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {"frag": ["1"], "at": ["0"]})
    assert r0.code == 200 and r0.body.startswith('<div class="diff-frag">')
    assert "<!doctype" not in r0.body.lower()
    # 대조(P18) — frag 없이 열면(창 손잡이가 스크립트 죽었을 때 쓰는 진짜 주소) 여전히 문서 전체다.
    page = codeview.handle("/code/edge/feat/wtdiff/doc/r.md", {})
    assert page.body.startswith("<!doctype html>")


# ── 트리·변경 화면(이슈 #746 판 2 — Task 6) ───────────────────────────────────

def test_new_folder_holding_only_new_files_expands(changes_wt):
    repo, work = changes_wt
    (work / "fresh").mkdir()
    (work / "fresh/one.py").write_text("z = 1\n")
    r = codeview.handle("/code/edge/feat/tree/fresh", {"frag": ["1"]})
    assert r.code == 200 and "one.py" in r.body
    assert codeview.handle("/code/edge/feat/tree/fresh", {"frag": ["1"], "wt": ["0"]}).code == 404


def test_gitignored_new_folder_is_never_listed_or_expanded(changes_wt):
    """보안 — 새 폴더 펼침은 `wtv.new_files`(변경 집합) 안의 경로만 낸다.
    gitignore 된 폴더는 `livediff.changes`(→ `git status --porcelain`, `--ignored`
    없이) 가 애초에 안 내 `new_files` 에 없다 — `test_gitignored_file_is_never_
    read_from_the_worktree` 와 같은 근거를 폴더 갈래로 옮긴 것. 대조(P18, 같은
    테스트 안 양성) — 변경 집합 안 폴더(fresh)는 정상 펼쳐진다."""
    repo, work = changes_wt
    (work / ".gitignore").write_text("secret/\n")
    (work / "secret").mkdir()
    (work / "secret/hidden.txt").write_text("SECRET\n")
    (work / "fresh").mkdir()
    (work / "fresh/one.py").write_text("z = 1\n")
    hidden = codeview.handle("/code/edge/feat/tree/secret", {"frag": ["1"]})
    assert hidden.code == 404 and "SECRET" not in hidden.body
    ok = codeview.handle("/code/edge/feat/tree/fresh", {"frag": ["1"]})
    assert ok.code == 200 and "one.py" in ok.body


def test_tree_root_body_shows_uncommitted_and_new_file_marks_by_default(changes_wt):
    """Step 3 — 보통 디렉터리도 `render_tree` 가 직접 `wtv` 를 구해 쓴다(`_dispatch_
    file` 은 새 폴더 갈래에서만 넘긴다). 대조(P18) — `wt=0`(커밋본 보기)에선 미커밋
    뿐인 doc/r.md·미추적 new.txt 둘 다 표식이 없다(merge-base 대비 커밋 표식
    전용, 기존 계약 그대로)."""
    body = codeview.handle("/code/edge/feat/tree", {}).body
    assert '<div class="row-name">doc/ <span class="badge">변경 1</span></div>' in body
    assert '<div class="row-name">new.txt <span class="pill ok">새 파일</span></div>' in body
    committed_only = codeview.handle("/code/edge/feat/tree", {"wt": ["0"]}).body
    assert '<div class="row-name">doc/</div></div></a>' in committed_only
    assert "new.txt" not in committed_only


def test_tree_wt_lookup_failure_shows_one_line_and_falls_back_to_snapshot_marks(changes_wt, monkeypatch):
    """P19 — `_wt_view` 실패는 트리도 blob 과 같은 계약이다: 조용히 커밋 표식으로
    물러나되 **전체 페이지에서만** 한 줄로 사실을 말한다. 조각(레일 폴더 펼침)엔
    그 줄이 없다 — 행 목록만 오는 자리라 산문 줄이 끼면 모양이 깨진다(양성 대조는
    바로 위 전체 페이지 단언, P18)."""
    def boom(*a, **k):
        raise RuntimeError("가상 git 오류")
    monkeypatch.setattr(livediff, "changes", boom)
    r = codeview.handle("/code/edge/feat/tree", {})
    assert r.code == 200
    assert "작업 트리 조회 실패 — 커밋본: 가상 git 오류" in r.body
    # 커밋 표식으로 물러난다 — doc/r.md 는 미커밋만 바뀌어 갈림점(main) 대비 커밋
    # 표식이 없다(작업 트리 모드였다면 배지가 섰을 자리, 기존 계약과 같은 문자열).
    assert '<div class="row-name">doc/</div></div></a>' in r.body
    frag = codeview.handle("/code/edge/feat/tree", {"frag": ["1"]})
    assert frag.code == 200 and "작업 트리 조회 실패" not in frag.body


def test_uncommitted_card_rows_open_code_not_live(changes_wt):
    body = codeview.handle("/code/edge/feat/changes", {}).body
    card = body[body.index("미커밋 — 워크트리"):]
    assert 'href="/code/edge/feat/blob/doc/r.md"' in card
    assert "/live/feat-wt/f/doc/r.md" not in card


def test_uncommitted_card_main_checkout_keeps_live_links(changes_wt):
    """P2 대조 — 본 체크아웃(main)의 미커밋 행은 여전히 `/live` 로 간다. `_wt_of`
    가 본 체크아웃을 작업 트리 모드에서 빼(skip_main) 그 ref 의 blob 은 늘
    커밋본만 여므로(`test_sha_ref_and_main_checkout_never_enter_worktree_mode`),
    미커밋 행을 `/code` 로 보내면 커밋본을 미커밋인 척 보여주는 거짓 화면이 된다."""
    repo, work = changes_wt
    (repo / "src/keep.py").write_text("x = 2\n")          # 본 체크아웃 자신의 미커밋 수정
    body = codeview.handle("/code/edge/main/changes", {}).body
    card = body[body.index("미커밋 — 워크트리"):]
    slug = os.path.basename(str(repo))
    assert f'href="/live/{slug}/f/src/keep.py?view=wt"' in card
    assert "/code/edge/main/blob/src/keep.py" not in card


# ── 자동 갱신 — 지문과 web/wt.js(이슈 #746 판 2 — Task 7) ───────────────────

def test_file_fingerprint_changes_when_the_disk_changes(changes_wt):
    repo, work = changes_wt
    fp = lambda: json.loads(codeview.handle("/code/edge/feat/blob/doc/r.md", {"wtfp": ["f"]}).body)["fp"]
    a = fp()
    (work / "doc/r.md").write_text("# 제목\n\n또 고침\n")
    assert fp() != a


def test_fingerprint_gate_matches_the_read_gate(changes_wt):
    """지문의 경로 관문은 blob 의 읽기 관문과 같다 — gitignore 된 파일은 지문도
    안 선다(둘 다 아니다: 추적도 안 되고 status 에도 안 뜬다). 새 미추적 파일·
    깨끗한 추적 파일(`wtfp=t` 인 트리 지문도 파일 관문을 먼저 지난다)은 선다.
    본 체크아웃(main)은 애초에 작업 트리 모드가 아니라 404."""
    repo, work = changes_wt
    (work / ".gitignore").write_text(".env\n")
    (work / ".env").write_text("SECRET=1\n")
    assert codeview.handle("/code/edge/feat/blob/.env", {"wtfp": ["f"]}).code == 404
    assert codeview.handle("/code/edge/feat/blob/new.txt", {"wtfp": ["f"]}).code == 200
    assert codeview.handle("/code/edge/feat/blob/src/keep.py", {"wtfp": ["t"]}).code == 200
    assert codeview.handle("/code/edge/main/blob/src/a.py", {"wtfp": ["f"]}).code == 404


def test_fingerprint_response_is_json_never_cached(changes_wt):
    """계약 — 몸통은 `{"fp": "<16hex>"}`, `Cache-Control: no-store`(2초 폴링이
    중간 프록시·브라우저 캐시에서 스테일 응답을 받으면 자동 갱신이 영영 안 뜬다)."""
    r = codeview.handle("/code/edge/feat/blob/src/keep.py", {"wtfp": ["f"]})
    assert r.code == 200 and r.ctype == "application/json"
    assert ("Cache-Control", "no-store") in r.headers
    assert re.fullmatch(r"[0-9a-f]{16}", json.loads(r.body)["fp"])


def test_render_time_tree_fingerprint_matches_the_wtfp_answer(changes_wt):
    """P38(리뷰 M8 격상) — `data-wttfp0` 은 렌더 시점의 트리 지문이다(wt.js 가 이 값으로
    `fpT` 를 씨앗한다). `_wt_view` 가 이미 구한 `ch_all` 로 `livediff._fp_of` 를 쓰므로
    같은 순간의 `?wtfp=t` 응답과 글자까지 같아야 한다 — 다르면(렌더 뒤 첫 트리 틱 전까지
    null 로 시작하면) 그 사이의 트리 변경이 기준선에 조용히 흡수돼 영영 안 잡힌다."""
    body = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    m = re.search(r'data-wttfp0="([0-9a-f]{16})"', body)
    assert m, body[:2000]
    t = json.loads(codeview.handle("/code/edge/feat/blob/src/a.py", {"wtfp": ["t"]}).body)["fp"]
    assert m.group(1) == t


def test_worktree_blob_ships_the_refresher_and_commit_view_does_not(changes_wt):
    assert ui.WT_JS in codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert ui.WT_JS not in codeview.handle("/code/edge/feat/blob/src/a.py", {"wt": ["0"]}).body


def test_wtstate_flags_uncommitted_for_the_client_to_suppress_blame_hints(changes_wt):
    """P32 — wt.js 는 스왑마다 이 표식을 보고 캐럿 blame 힌트·띠를 죽인다(HEAD
    줄 번호에 묶인 값이라 미커밋 줄엔 못 믿는다). 양성 대조(P18) — 같은 wt 모드
    라도 미커밋이 아닌 파일엔 이 표식이 없다(캐럿 힌트가 그대로 산다,
    `test_worktree_blob_reads_the_disk_not_the_snapshot` 의 data-annot 대조와 짝)."""
    unc_body = codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body
    assert 'class="wtstate"' in unc_body and 'data-wtunc="1"' in unc_body
    clean_body = codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    assert 'class="wtstate"' in clean_body and 'data-wtunc="1"' not in clean_body


def test_md_render_mode_carries_the_refresher_without_blob_js(changes_wt):
    """md 렌더(기본 화면)는 스크립트가 없다(BLOB_JS 조차 안 붙는다, 브리프 주석
    「스크립트 없음」) — 그래도 작업 트리 모드면 이 카드가 통째로 wt.js 의
    대상(`wtcode wtmd`)이니 WT_JS 한 줄은 본문 끝에 붙어야 스스로 갱신된다."""
    body = codeview.handle("/code/edge/feat/blob/doc/r.md", {}).body
    assert 'class="card wtcode wtmd mdread"' in body
    assert ui.BLOB_JS not in body
    assert ui.WT_JS in body
    # 양성 대조(P18, 리뷰 M1) — 같은 파일의 `v=src`(원문) 화면은 BLOB_JS 를 그대로
    # 싣는다. 위 부재 단언이 "BLOB_JS 가 아예 안 실리는 상수라 늘 통과"하는 항진이
    # 아님을 보인다.
    assert ui.BLOB_JS in codeview.handle("/code/edge/feat/blob/doc/r.md", {"v": ["src"]}).body


def test_refresher_ships_on_every_chip_kind(changes_wt):
    """P14 — WT_JS 는 `.wtstate` chip 과 같은 기준(code·json·md·html)으로 실린다.
    세 kind(html·json·code, md 는 위에서 이미 잰다)를 한 번에 커밋 뒤 미커밋
    수정을 얹어 wt 모드로 연다."""
    repo, work = changes_wt
    (work / "index.html").write_text("<html><body>hi</body></html>\n")
    (work / "data.json").write_text('{"a": 1}\n')
    _g(work, "add", "index.html", "data.json")
    _g(work, "commit", "-q", "-m", "html·json 추가")
    (work / "index.html").write_text("<html><body>hi 고침</body></html>\n")
    (work / "data.json").write_text('{"a": 2}\n')
    for path in ("index.html", "data.json", "src/a.py"):
        assert ui.WT_JS in codeview.handle(f"/code/edge/feat/blob/{path}", {}).body, path


# ── 코멘트 바구니 — web/tray.js(이슈 #746 판 2 Task 9) ─────────────────────

def test_code_pages_carry_the_tray_host_with_the_token(changes_wt):
    body = codeview.handle("/code/edge/feat/blob/src/a.py", {}, token="tok").body
    assert 'id="codetray"' in body and 'data-token="tok"' in body
    assert "/code-inbox/targets?repo=edge&amp;ref=feat" in body and ui.TRAY_JS in body
    assert 'data-token=""' in codeview.handle("/code/edge/feat/blob/src/a.py", {}).body
    # fix round 1, 판정 P47 — 곳 수 상한의 SOT 는 `codeinbox.ITEMS_MAX` 하나다. 트레이의
    # `data-max` 는 그 값을 그대로 낸다 — 숫자를 여기 박으면(예: `data-max="20"`) 상수가
    # 바뀌어도 이 테스트가 조용히 낡은 값과 우연히 계속 맞아떨어질 수 있다.
    assert f'data-max="{codeinbox.ITEMS_MAX}"' in body


def test_tray_host_is_desktop_only_like_the_rail(repo):
    """P18 — 대조(precedent: `test_rail_is_absent_in_panel_mode_and_on_the_landing`,
    tests/test_codeview.py:2796 어름) 없이 부재만 재면 바구니를 아예 안 만들어도
    초록이다(`_rail` 이 `chrome=0` 이면 `\"\"` 를 돌려줘 바구니도 함께 빠진다 —
    판정 P9). 양쪽을 한 화면·한 테스트에서 잰다."""
    path = "/code/edge/main/blob/src/A.java"
    assert 'id="codetray"' in codeview.handle(path, {}).body                # 양성 대조
    ui.set_chrome(False)
    try:
        assert 'id="codetray"' not in codeview.handle(path, {}).body
    finally:
        ui.set_chrome(True)


def test_tray_key_is_documented_and_routed():
    """P18 — `\"case 'c':\" in js` 만으로는 그 한 줄이 통째로 다른 동작으로 바뀌어도
    (호출하는 함수 이름이 달라져도) 초록이다. tests/test_keys.py:227-238 의 선례처럼
    KEYS_JS 에서 그대로 복사한 byte-exact 줄로 박는다."""
    import keys_page
    assert any("코멘트 바구니" in desc for _k, desc in keys_page.FIXED)
    assert ("        case 'c':e.preventDefault();codeTrayAdd();break;   "
            "/* /code 코멘트 바구니에 담기(#746) — 없으면 아무 일 없음 */") in ui.KEYS_JS
    assert "function codeTrayAdd(){if(window._codeTray)window._codeTray.add();}" in ui.KEYS_JS


# ── 코드 추적 조각 `…/trace/<경로>`(이슈 #749 명세 §7.8) ─────────────────────

_TRACE_TREE = {
    "src/t/Handler.java": "package t;\npublic interface Handler {\n    void run();\n}\n",
    "src/t/Base.java": "package t;\npublic abstract class Base implements Handler { // <i>base</i>\n"
                       "    public void run() {}\n}\n",
    "src/t/Alpha.java": "package t;\npublic class Alpha extends Base {\n    public void run() {}\n}\n",
    "src/t/Beta.java": "package t;\npublic class Beta\n    extends Base {\n"
                       "    public void helper() {}\n}\n",
    "src/t/Gamma.java": "package t;\npublic class Gamma implements Handler, java.io.Serializable {\n"
                        "    public void run() {}\n}\n",
    "src/t/Use.java": "package t;\nclass Use {\n    Handler h;\n"
                      "    // Handler <script>alert(1)</script> & co\n    String s = \"Handler\";\n"
                      "    int onlyOnce;\n}\n",
    "src/t/Box.java": "package t;\npublic class Box<T extends Comparable<T>> extends Base {\n}\n",
    "doc/q&a.md": "Handler 문서\n",
    # 메서드 단위 — 수정자 없는 인터페이스 메서드와 같은 줄 @Override(M 레인이 못 보는 꼴)
    "src/j/Job.java": "package j;\npublic interface Job {\n    String key();\n"
                      "    void exec(Ctx ctx) throws Exception;\n}\n",
    "src/j/JobA.java": "package j;\npublic class JobA implements Job {\n"
                       "    @Override public String key() { return \"a\"; }\n"
                       "    @Override public void exec(Ctx ctx) {\n        exec(ctx);\n    }\n}\n",
    "src/j/JobB.java": "package j;\npublic class JobB implements Job {\n    @Override\n"
                       "    public void exec(Ctx ctx) throws Exception {\n        this.exec(ctx);\n    }\n}\n",
    "src/j/JobC.java": "package j;\npublic class JobC extends JobA {\n"
                       "    @Override public void exec(Ctx ctx) { super.exec(ctx); }\n}\n",
}


@pytest.fixture
def tracesnap(repo):
    """상속 한 벌 — Handler ← Base ← Alpha·Beta(여러 줄 선언), Handler ← Gamma(+ 저장소 밖
    Serializable). 스냅샷 색인은 `codecache.snapshot` 이 트랜잭션 안에서 짓는다."""
    path, _ = repo
    _commit(path, "[#749] 추적", **_TRACE_TREE)
    return path


def _trace(p, op, w, **kw):
    q = {"op": [op], "w": [w]}
    q.update({k: [v] for k, v in kw.items()})
    return codeview.handle("/code/edge/main/trace/" + p, q)


def _rows_of(body):
    # 행의 「경로:줄」 — 두 토막(.trdir·.trname)으로 나뉜 뒤로는 전체를 title 이 싣는다
    return re.findall(r'class="trpath" title="([^"]+)"', body)


def test_trace_is_a_fragment_with_one_jump_for_a_single_target(tracesnap):
    r = _trace("src/t/Use.java", "def", "Handler", l="3")
    assert r.code == 200 and r.body.startswith('<div class="trace"')
    assert "<html" not in r.body.lower()
    # 바로 가는 주소도 `url()` 이 짓는다 — 지금 파일이 탭으로 남는다(명세 §7.6)
    assert 'data-jump="/code/edge/main/blob/src/t/Handler.java?t=src%2Ft%2FUse.java#L2"' in r.body
    assert "trace" in codeview.ACTIONS and codeview.FRAG_ROOT["trace"] == "trace"


def test_trace_def_many_puts_the_current_file_first(tracesnap):
    r = _trace("src/t/Gamma.java", "def", "run", l="3")
    assert r.code == 200 and "data-jump" not in r.body
    assert _rows_of(r.body) == ["src/t/Gamma.java:3", "src/t/Alpha.java:3", "src/t/Base.java:3"]
    assert "<b>정의</b> <code>run</code> · 3" in r.body


def test_trace_none_says_why_and_links_the_search_screen(tracesnap):
    r = _trace("src/t/Use.java", "def", "Nowhere")
    assert r.code == 200 and _rows_of(r.body) == [] and "data-jump" not in r.body
    assert 'class="trnone"' in r.body and "색인에 이 이름의 선언이 없다" in r.body
    assert 'href="/code/edge/main?q=Nowhere&amp;w=1&amp;c=s"' in r.body
    assert "검색 화면에서 찾기" in r.body


def test_trace_ref_is_a_word_search_with_definition_badge(tracesnap):
    """사용처는 글자 일치다 — 주석·문자열 안의 같은 낱말도 걸리고, 머리에 그렇게 적는다.
    색인이 아는 정의 줄에는 「정의」 표시."""
    r = _trace("src/t/Use.java", "ref", "Handler", l="3")
    rows = _rows_of(r.body)
    assert rows[:3] == ["src/t/Use.java:3", "src/t/Use.java:4", "src/t/Use.java:5"]
    assert set(rows[3:]) == {"doc/q&amp;a.md:1", "src/t/Base.java:2", "src/t/Gamma.java:2",
                             "src/t/Handler.java:2"}
    assert "글자 일치" in r.body and r.body.count('class="trdef">정의<') == 1
    assert "<mark>Handler</mark>" in r.body


def test_trace_escapes_line_text_and_paths(tracesnap):
    r = _trace("src/t/Use.java", "ref", "Handler")
    assert "<script>" not in r.body and "&lt;script&gt;alert(1)&lt;/script&gt;" in r.body
    # 다른 파일로 가는 행은 지금 파일을 탭(`t=`)으로 싣는다 — 경로의 `&` 는 주소에서 %26
    assert "&amp; co" in r.body and 'href="/code/edge/main/blob/doc/q%26a.md?t=src%2Ft%2FUse.java#L1"' in r.body
    for bad in ("<b>", "a b", "", "x" * 201):
        r = codeview.handle("/code/edge/main/trace/src/t/Use.java",
                            {"op": ["def"], "w": [bad]})
        assert r.code == 404 and r.body.startswith('<div class="trace"'), bad


def test_trace_rejects_unknown_op_as_a_fragment(tracesnap):
    r = _trace("src/t/Use.java", "callers", "Handler")
    assert r.code == 404 and r.body.startswith('<div class="trace"')


@pytest.mark.parametrize("p", BAD_PATHS)
def test_trace_path_gate_is_the_blob_gate(repo, p, monkeypatch):
    path, (s1, s2) = repo
    codeview.get_snap("edge", s2)
    _forbid_engine(monkeypatch)
    r = codeview.handle("/code/edge/main/trace/" + p.replace("\0", "%00"),
                        {"op": ["def"], "w": ["A"]})
    assert r.code == 404 and r.body.startswith('<div class="trace"'), p


def test_trace_impl_type_follows_children_through_multiline_declarations(tracesnap):
    r = _trace("src/t/Handler.java", "impl", "Handler", l="2")
    assert sorted(_rows_of(r.body)) == ["src/t/Alpha.java:2", "src/t/Base.java:2", "src/t/Beta.java:2",
                                        "src/t/Box.java:2", "src/t/Gamma.java:2"]


def test_trace_super_type_climbs_and_names_outside_parents(tracesnap):
    r = _trace("src/t/Alpha.java", "super", "Alpha", l="2")
    assert _rows_of(r.body) == ["src/t/Base.java:2", "src/t/Handler.java:2"]
    r = _trace("src/t/Gamma.java", "super", "Gamma", l="2")
    assert 'data-jump="/code/edge/main/blob/src/t/Handler.java' in r.body
    assert "저장소 밖 부모: Serializable" in r.body


def test_trace_impl_method_from_its_declaring_file(tracesnap):
    """메서드 — 커서 줄을 품는 타입(Base)의 자식들 파일에서 같은 이름 메서드."""
    r = _trace("src/t/Base.java", "impl", "run", l="3")
    assert 'data-jump="/code/edge/main/blob/src/t/Alpha.java' in r.body


def test_trace_impl_method_elsewhere_starts_from_every_declaring_type(tracesnap):
    """보고 있는 파일(Use)엔 run 선언이 없다 — run 을 선언한 타입 모두(Base·Alpha·Gamma)에서
    자식을 따라간다. Alpha 는 Base 의 자식이라 구현으로 선다. 머리에 그 사실을 적는다(리뷰
    라운드 1 Minor 6 — 「이 이름을 선언한 타입 모두에서」는 M 레인만 본다는 과장이었다)."""
    r = _trace("src/t/Use.java", "impl", "run", l="3")
    assert "보고 있는 파일에 이 메서드 선언이 없어" in r.body
    assert "줄 머리 수정자, M 레인" in r.body
    assert _rows_of(r.body) == ["src/t/Alpha.java:3"]


def test_trace_super_method_finds_every_parent_declaration(tracesnap):
    """부모 쪽 선언은 색인 M 행(Base)과 추적 쪽 선언 판정(Handler 의 수정자 없는 `void run();`)을
    함께 본다 — 가까운 부모부터."""
    r = _trace("src/t/Alpha.java", "super", "run", l="3")
    assert _rows_of(r.body) == ["src/t/Base.java:3", "src/t/Handler.java:3"]


def test_trace_super_method_with_only_external_parents_is_not_contradictory(repo):
    """`class Task implements Runnable` — 저장소 안 부모가 없을 때 「저장소 밖 부모:
    Runnable」과 「extends·implements 가 없다」가 함께 뜨면 모순이다(리뷰 라운드 1
    Important 1 측정 사례). why 는 note 와 같은 문장이어야 한다."""
    path, _ = repo
    _commit(path, "ext", **{"src/x/Task.java": "class Task implements Runnable {\n"
                                                "    @Override public void run() {}\n}\n"})
    r = _trace("src/x/Task.java", "super", "run", l="2")
    assert _rows_of(r.body) == [] and "data-jump" not in r.body
    assert "저장소 밖 부모: Runnable" in r.body
    assert "타입에 extends·implements 가 없다" not in r.body


def test_trace_impl_and_super_exclude_the_cursors_own_declaration(repo):
    """중첩 클래스가 인터페이스와 한 파일에 있으면 `_decl_hits` 의 파일 단위 스캔이 커서
    자신의 선언 줄도 함께 집어 온다(리뷰 라운드 1 Minor 2 측정 사례) — 그 한 줄만 빼야
    구현 1개(Noop)·상위 1개(Handler)로 서서 둘 다 `data-jump`."""
    path, _ = repo
    _commit(path, "nested", **{"src/n/Handler.java": (
        "interface Handler {\n"
        "  void run();\n"
        "  class Noop implements Handler {\n"
        "    public void run() {}\n"
        "  }\n"
        "}\n")})
    i = _trace("src/n/Handler.java", "impl", "run", l="2")
    assert _rows_of(i.body) == ["src/n/Handler.java:4"]
    assert 'data-jump="/code/edge/main/blob/src/n/Handler.java#L4"' in i.body
    u = _trace("src/n/Handler.java", "super", "run", l="4")
    assert _rows_of(u.body) == ["src/n/Handler.java:2"]
    assert 'data-jump="/code/edge/main/blob/src/n/Handler.java#L2"' in u.body


# 커서 줄을 품는 타입(최종 리뷰 Important 1) — 「그 줄 이하의 가장 가까운 T」(`decl_at`)는
# 메서드 위에 이미 닫힌 중첩 타입이 있으면(한 줄 `record … {}` 라도) 그 타입을 골라 바깥
# 타입의 부모·자식을 아예 안 훑었다. 리뷰어 합성 재현의 꼴 그대로 — 한 줄 record 와 여러 줄 클래스.
_CLOSED_NESTED = {
    "one-line-record": "    private record Pair(int a, int b) {}\n",
    "closed-class": "    static class Helper {\n        void help() {}\n    }\n",
}


@pytest.mark.parametrize("nested", sorted(_CLOSED_NESTED))
def test_trace_method_below_a_closed_nested_type_starts_from_the_outer_type(repo, nested):
    """`Impl extends Base` 의 멤버 `run` 위에 닫힌 중첩 타입이 있다 — u 는 Base 의 선언으로,
    i 는 `Kid extends Impl` 의 override 로 바로 가야 한다. 전에는 중첩 타입을 골라 빈 목록에
    「보고 있는 파일의 타입에 extends·implements 가 없다」·「이 타입을 extends·implements 한
    타입이 색인에 없다」라는 거짓 까닭을 냈다."""
    path, _ = repo
    impl = ("package s;\npublic class Impl extends Base {\n" + _CLOSED_NESTED[nested]
            + "\n    @Override public void run() {}\n}\n")
    line = impl.splitlines().index("    @Override public void run() {}") + 1
    _commit(path, "closed-nested", **{
        "src/s/Base.java": "package s;\npublic abstract class Base {\n    public abstract void run();\n}\n",
        "src/s/Impl.java": impl,
        "src/s/Kid.java": ("package s;\npublic class Kid extends Impl {\n"
                           "    @Override public void run() {}\n}\n")})
    u = _trace("src/s/Impl.java", "super", "run", l=str(line))
    assert 'data-jump="/code/edge/main/blob/src/s/Base.java?t=src%2Fs%2FImpl.java#L3"' in u.body, u.body[:300]
    i = _trace("src/s/Impl.java", "impl", "run", l=str(line))
    assert 'data-jump="/code/edge/main/blob/src/s/Kid.java?t=src%2Fs%2FImpl.java#L3"' in i.body, i.body[:300]


def test_trace_method_inside_a_nested_type_stays_on_the_nested_type(repo):
    """반대 면 — 중첩 타입 **안**의 메서드(L5)는 여전히 중첩 타입(Inner)으로 선다: u 는 Inner 의
    부모 Other, i 는 Inner 의 자식 InnerKid. 같은 파일에서 닫힌 Inner 밑의 바깥 멤버(L7)는
    바깥 타입(Outer)으로 선다 — 전에는 Inner 로 서서 Other·InnerKid 를 냈다(빈 목록이 아니라
    틀린 목록)."""
    path, _ = repo
    _commit(path, "nested-inside", **{
        "src/v/Base.java": "package v;\npublic class Base {\n    public void go() {}\n}\n",
        "src/v/Other.java": "package v;\npublic class Other {\n    public void go() {}\n}\n",
        "src/v/Outer.java": ("package v;\npublic class Outer extends Base {\n"
                             "    private record Pair(int a) {}\n"
                             "    static class Inner extends Other {\n"
                             "        @Override public void go() {}\n"
                             "    }\n"
                             "    @Override public void go() {}\n}\n"),
        "src/v/InnerKid.java": ("package v;\npublic class InnerKid extends Outer.Inner {\n"
                                "    @Override public void go() {}\n}\n"),
        "src/v/OuterKid.java": ("package v;\npublic class OuterKid extends Outer {\n"
                                "    @Override public void go() {}\n}\n")})
    jump = 'data-jump="/code/edge/main/blob/src/v/{}.java?t=src%2Fv%2FOuter.java#L3"'
    assert jump.format("Other") in _trace("src/v/Outer.java", "super", "go", l="5").body
    assert jump.format("InnerKid") in _trace("src/v/Outer.java", "impl", "go", l="5").body
    assert jump.format("Base") in _trace("src/v/Outer.java", "super", "go", l="7").body
    assert jump.format("OuterKid") in _trace("src/v/Outer.java", "impl", "go", l="7").body


def test_trace_method_with_no_declaration_in_sight_says_where_to_go(tracesnap):
    """보고 있는 파일에 선언이 없고 색인 M 행도 그 이름을 모르면(`key` 는 수정자 없는 인터페이스
    선언과 같은 줄 @Override 뿐이다) 빈 목록 대신 까닭을 말한다. Java 밖 파일은 따로 말한다."""
    assert "선언이 있는 파일에서 다시 불러라" in _trace("src/t/Use.java", "impl", "key", l="3").body
    assert "Java 타입·메서드만 따라간다" in _trace("doc/r.md", "super", "run", l="1").body


def test_trace_cycle_does_not_loop_or_list_the_start(repo):
    path, _ = repo
    _commit(path, "cycle", **{"src/c/A.java": "public class A extends B {\n}\n",
                              "src/c/B.java": "public class B extends A {\n}\n"})
    assert _rows_of(_trace("src/c/A.java", "impl", "A").body) == ["src/c/B.java:1"]
    assert _rows_of(_trace("src/c/A.java", "super", "A").body) == ["src/c/B.java:1"]
    _commit(path, "cycle-m", **{"src/c/A.java": "public class A extends B {\n    @Override public void go() {}\n}\n",
                                "src/c/B.java": "public class B extends A {\n    @Override public void go() {}\n}\n"})
    assert _rows_of(_trace("src/c/A.java", "impl", "go", l="2").body) == ["src/c/B.java:2"]
    assert _rows_of(_trace("src/c/A.java", "super", "go", l="2").body) == ["src/c/B.java:2"]


def test_trace_def_impl_super_stop_at_the_cap(repo):
    """상한 100 — 정의는 전체 수를 알아 「N개 중 100」, 따라가기(구현·상위)는 상한에서
    멈춰 전체를 모르니 「100개까지」. 셋 다 끝에 검색 화면 링크."""
    path, _ = repo
    n = codetrace.TRACE_MAX + 3
    files = {f"src/k/K{i}.java": f"public class K{i} extends K{i + 1} {{\n}}\n" for i in range(n)}
    files[f"src/k/K{n}.java"] = f"public class K{n} {{\n}}\n"
    files.update({f"src/w/W{i}.java": f"public class W{i} extends Wide {{\n    public void dup() {{}}\n}}\n"
                  for i in range(n)})
    files["src/w/Wide.java"] = "public class Wide {\n    public void dup() {}\n}\n"
    _commit(path, "cap", **files)
    r = _trace("src/w/Wide.java", "def", "dup")
    assert len(_rows_of(r.body)) == codetrace.TRACE_MAX and f"{n + 1}개 중 {codetrace.TRACE_MAX}" in r.body
    r = _trace("src/w/Wide.java", "impl", "Wide")
    assert len(_rows_of(r.body)) == codetrace.TRACE_MAX and "개까지" in r.body
    r = _trace("src/w/Wide.java", "impl", "dup", l="2")
    assert len(_rows_of(r.body)) == codetrace.TRACE_MAX and "개까지" in r.body
    r = _trace("src/k/K0.java", "super", "K0")
    assert len(_rows_of(r.body)) == codetrace.TRACE_MAX and "검색 화면에서 찾기" in r.body


def test_trace_impl_overload_cap_keeps_total_unknown_when_traversal_itself_capped(repo):
    """타입 따라가기(`_descend`)가 100개에서 멈추면 그 뒤 진짜 개수는 모른다 — 상한 100개
    각각에 오버로드(`run()`·`run(int)`)가 있어 메서드 선언 히트가 200개로 불어나도
    「200개 중 100」이 아니라 「100개까지」(리뷰 라운드 1 Minor 1 측정 사례: 101번째
    이후 서브타입의 오버로드까지 있으니 진짜 총계는 202보다 크다)."""
    path, _ = repo
    n = codetrace.TRACE_MAX + 1
    files = {f"src/o/O{i}.java": (f"public class O{i} extends Over {{\n"
                                   f"    public void run() {{}}\n"
                                   f"    public void run(int x) {{}}\n}}\n")
             for i in range(n)}
    files["src/o/Over.java"] = "public class Over {\n    public void run() {}\n}\n"
    _commit(path, "overload-cap", **files)
    r = _trace("src/o/Over.java", "impl", "run", l="2")
    assert len(_rows_of(r.body)) == codetrace.TRACE_MAX
    assert "개까지" in r.body and "개 중" not in r.body


def test_trace_ref_cap_counts_every_line_and_keeps_the_current_file_first(repo):
    path, _ = repo
    _commit(path, "many", **{"src/m/Many.java": "class Many {\n" + "  // needle\n" * 120 + "}\n",
                             "src/m/Other.java": "class Other { int needle; }\n// needle\n"})
    r = _trace("src/m/Other.java", "ref", "needle")
    rows = _rows_of(r.body)
    assert len(rows) == codetrace.TRACE_MAX
    assert rows[:2] == ["src/m/Other.java:1", "src/m/Other.java:2"]
    assert "검색 화면에서 모두(총 122줄)" in r.body


def test_trace_worktree_view_says_commit_based(tracesnap, monkeypatch):
    monkeypatch.setattr(codeview, "_wt_of", lambda spec, ref, q: object())
    assert "커밋 기준" in _trace("src/t/Use.java", "def", "run").body
    monkeypatch.setattr(codeview, "_wt_of", lambda spec, ref, q: None)
    assert "커밋 기준" not in _trace("src/t/Use.java", "def", "run").body


def test_trace_rebuilds_an_old_index_on_first_read(tracesnap):
    """이 판 전에 푼 스냅샷(표지 없는 색인) — 첫 추적이 다시 지어 구현이 선다."""
    import symbols
    snap = codeview.get_snap("edge", codeview.resolve_ref("edge", "main")[1])
    with open(snap.symbols, encoding="utf-8") as f:
        old = [ln for ln in f.read().splitlines()[1:] if ln.split("\x1f")[1] != "E"]
    with open(snap.symbols, "w", encoding="utf-8") as f:
        f.write("\n".join(old) + "\n")
    assert symbols.load(snap.symbols).version == ""
    assert len(_rows_of(_trace("src/t/Handler.java", "impl", "Handler").body)) == 5
    assert symbols.load(snap.symbols).version == symbols.MARK[3]


def test_trace_works_on_a_new_worktree_file_and_says_commit_based(changes_wt):
    """커밋 전 새 파일(스냅샷 밖)에서도 추적이 선다 — 그 경로는 읽지 않고 「보고 있는 파일
    먼저」의 기준으로만 쓴다. 작업 트리 보기라 목록 머리에 「커밋 기준」."""
    r = codeview.handle("/code/edge/feat/trace/new.txt", {"op": ["def"], "w": ["a"]})
    assert r.code == 200 and r.body.startswith('<div class="trace"')
    assert "커밋 기준" in r.body and 'data-jump="/code/edge/feat/blob/src/a.py' in r.body
    assert codeview.handle("/code/edge/feat/trace/nope.txt", {"op": ["def"], "w": ["a"]}).code == 404


@pytest.fixture
def trace_new_java_wt(tmp_path, monkeypatch):
    """워크트리 + 커밋된 Handler·Impl 한 벌 — 커밋 전 새 `.java` 파일에서 구현·상위를
    부를 때(`here_ok=False`) 그 파일 자신의 내용은 읽지 않았다는 것만 확인하는 용도.
    `changes_wt` 는 Java 파일이 없어 이 용도로 못 쓴다."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _g(repo, "init", "-q", "-b", "main")
    _commit(repo, "base", **{
        "src/u/Handler.java": "package u;\npublic interface Handler {\n    void run();\n}\n",
        "src/u/Impl.java": "package u;\npublic class Impl implements Handler {\n"
                           "    public void run() {}\n}\n"})
    work = tmp_path / "u-wt"
    _g(repo, "worktree", "add", "-q", "-b", "ufeat", str(work))
    (work / "src/u").mkdir(parents=True, exist_ok=True)
    (work / "src/u/New.java").write_text(
        "package u;\npublic class New implements Handler {\n    public void run() {}\n}\n")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo),))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    codeview._BRANCH_MAP_CACHE.clear()
    codeview._CHANGED_SET_CACHE.clear()
    return repo, work


def test_trace_impl_and_super_on_an_uncommitted_java_file_are_commit_based(trace_new_java_wt):
    """커밋 전 새 `.java` 파일에서 i·u — 그 파일은 아예 안 읽었으니 「이 파일에 선언이
    없다」가 아니라 「커밋되지 않았다」로 말한다(리뷰 라운드 1 Important 1·Minor 5)."""
    i = codeview.handle("/code/edge/ufeat/trace/src/u/New.java",
                        {"op": ["impl"], "w": ["run"], "l": ["3"]})
    assert i.code == 200 and i.body.startswith('<div class="trace"')
    assert "커밋되지 않아 색인에 없다" in i.body
    assert "보고 있는 파일에 이 메서드 선언이 없" not in i.body
    u = codeview.handle("/code/edge/ufeat/trace/src/u/New.java",
                        {"op": ["super"], "w": ["run"], "l": ["3"]})
    assert u.code == 200 and u.body.startswith('<div class="trace"')
    assert "커밋되지 않아 색인에 없다" in u.body
    assert "보고 있는 파일의 타입에 extends·implements 가 없다" not in u.body


@pytest.mark.parametrize("p,op,w,n", [
    ("src/t/Use.java", "def", "Nowhere", 0), ("src/t/Use.java", "def", "Handler", 1),
    ("src/t/Gamma.java", "def", "run", 3),
    ("src/t/Use.java", "ref", "Nowhere", 0), ("src/t/Use.java", "ref", "onlyOnce", 1),
    ("src/t/Use.java", "ref", "Handler", 7),
    ("src/t/Gamma.java", "impl", "Gamma", 0), ("src/t/Gamma.java", "impl", "Serializable", 1),
    ("src/t/Handler.java", "impl", "Handler", 5),
    ("src/t/Handler.java", "super", "Handler", 0), ("src/t/Gamma.java", "super", "Gamma", 1),
    ("src/t/Alpha.java", "super", "Alpha", 2),
    ("src/j/Job.java", "impl", "exec", 3), ("src/j/Job.java", "impl", "key", 1),
    ("src/j/JobA.java", "super", "exec", 1), ("src/j/JobC.java", "super", "exec", 2),
])
def test_trace_zero_one_many_for_every_op(tracesnap, p, op, w, n):
    """0 은 까닭 한 줄과 검색 링크, 1 은 `data-jump`(목록 없이 바로), 여럿은 목록이다."""
    body = _trace(p, op, w).body
    assert len(_rows_of(body)) == n, body[:300]
    assert ("data-jump=" in body) == (n == 1)
    assert ('class="trnone"' in body) == (n == 0)


@pytest.mark.parametrize("p,op,w,raw,escaped", [
    ("src/t/Use.java", "ref", "Handler", "<script>", "&lt;script&gt;alert(1)&lt;/script&gt;"),
    ("src/t/Use.java", "def", "Box", "<T extends", "&lt;T extends Comparable&lt;T&gt;&gt;"),
    ("src/t/Handler.java", "impl", "Handler", "<i>", "&lt;i&gt;base&lt;/i&gt;"),
    ("src/t/Alpha.java", "super", "Alpha", "<i>", "&lt;i&gt;base&lt;/i&gt;"),
])
def test_trace_escapes_line_text_for_every_op(tracesnap, p, op, w, raw, escaped):
    body = _trace(p, op, w).body
    assert raw not in body and escaped in body


# ── 메서드 선언 판정 `codetrace._method_decls`(이슈 #749 — M 레인 사각을 추적 층에서 닫는다) ──

@pytest.mark.parametrize("line", [
    "    void run(JobContext ctx) throws Exception;",
    "    ExecResult run(BatchJobDef job, Writer log);",
    "    @Override public ExecResult run(BatchJobDef job, Writer log) {",
    "    @Override public void run() {",
    "    public void run() {",
    "    public static <T extends Comparable<T>> List<T> run(T a) {",
    "    protected final synchronized String[] run(int n) {",
    "    default void run() {",
    '    @SuppressWarnings({"a", "b"}) @Deprecated public java.util.Map<String, Object> run() {',
    "    abstract void run();",
    "    private native int run(long p);",
    "    public @Nullable String run() {",
    "    public <T> T run(T x) {",
    "    void run (Ctx c);",
])
def test_method_decls_accepts_declarations(line):
    assert codetrace._method_decls([line], "run") == [1]


@pytest.mark.parametrize("line", [
    "        run(ctx);",
    "        x.run(ctx);",
    "        this.run();",
    "        super.run();",
    "        new Foo().run();",
    "        return run(x);",
    "        throw run(x);",
    "        if (run()) {",
    "        String s = run();",
    "        else run();",
    "        } else run();",
    "            case A: run(); break;",
    "        yield run(x);",
    "        assert run() : \"x\";",
    "        // void run(Ctx c);",
    "     * void run(Ctx c);",
    "    /* void run(Ctx c); */",
    "        Runnable run = () -> {};",
    "        synchronized (lock) { run(); }",
    "        int run;",
    "        foo.bar().run(x);",
    "        Foo.<String>run(x);",
    "    void runner(Ctx c);",
    "    void rerun(Ctx c);",
    "    public run(int a) {",
    "    static run(int a) {",
    "    record run(int a) {",
])
def test_method_decls_rejects_calls_and_statements(line):
    assert codetrace._method_decls([line], "run") == []


def test_type_at_uses_indentation_and_falls_back_to_decl_at():
    """커서 줄을 품는 타입 `codetrace._type_at` — 그 줄 이하의 T 가운데 선언 줄을 커서 줄보다
    얕게 들여 쓴 가장 가까운 것. 들여쓰기로 못 가르면 `decl_at`(그 줄 이하의 가장 가까운 T)
    으로 물러난다: 커서 줄과 그 위 T 선언 줄들의 들여쓰기에 탭과 공백이 섞였을 때, 더 얕은
    후보가 없을 때, 그 줄의 글이 없을 때."""
    import symbols
    ix = symbols.Index([("Outer", "T", "a/O.java", "1"), ("P", "T", "a/O.java", "2")])

    def at(lines, n=3):
        t = codetrace._type_at(ix, "a/O.java", n, lines)
        return t and t.name

    assert ix.decl_at("a/O.java", 3).name == "P"
    assert at(["class Outer {", "    record P(int a) {}", "    void run() {}", "}"]) == "Outer"
    assert at(["class Outer {", "\trecord P(int a) {}", "\tvoid run() {}", "}"]) == "Outer"   # 탭만 — 규칙대로
    # 섞임 — 길이만 재면 P(공백 넷)가 커서(탭 둘)보다 깊어 Outer 가 서지만, 그 비교를 믿지 않는다
    assert at(["class Outer {", "    record P(int a) {}", "\t\tvoid run() {}", "}"]) == "P"
    assert at(["class Outer {", "    record P(int a) {}", " \tvoid run() {}", "}"]) == "P"     # 커서 줄 안에서 섞임
    assert at(["class Outer {", "record P(int a) {}", "void run() {}", "}"]) == "P"           # 더 얕은 후보 없음
    assert at([]) == "P"                                                                        # 줄 글 없음
    assert at(["class Outer {", "    record P(int a) {}", "    void run() {}", "}"], 0) is None


def test_trace_impl_from_an_interface_method_without_modifiers(tracesnap):
    """수정자 없는 인터페이스 선언(`void exec(Ctx ctx) throws Exception;`)에서 i — E 로 닿은 자식
    파일들의 선언을 낸다: 같은 줄 @Override(JobA·JobC, M 레인 밖)와 제 줄 @Override(JobB).
    호출 줄(`exec(ctx);`, `this.exec(ctx);`, `super.exec(ctx)`)은 선언이 아니다."""
    r = _trace("src/j/Job.java", "impl", "exec", l="4")
    assert _rows_of(r.body) == ["src/j/JobA.java:4", "src/j/JobB.java:4", "src/j/JobC.java:3"]
    assert "보고 있는 파일에 이 메서드 선언이 없어" not in r.body


def test_trace_super_from_a_same_line_override_jumps_to_the_interface(tracesnap):
    """같은 줄 @Override 메서드에서 u — 부모 하나(Job)의 수정자 없는 선언 하나로 바로 간다."""
    r = _trace("src/j/JobA.java", "super", "exec", l="4")
    assert 'data-jump="/code/edge/main/blob/src/j/Job.java?t=src%2Fj%2FJobA.java#L4"' in r.body
    r = _trace("src/j/JobC.java", "super", "exec", l="3")
    assert _rows_of(r.body) == ["src/j/JobA.java:4", "src/j/Job.java:4"]


# ── 코드 추적 화면 쪽 — web/trace.js(이슈 #749 명세 §7.5·§7.6) ────────────────

def test_trace_js_rides_after_blob_js_on_the_three_code_views(repo):
    """BLOB_JS 가 서는 세 갈래(코드·html·md 원문)에만, 그 뒤에 — `window._codeCaret` 을 쓴다.
    조각 주소는 태그가 나르고, 「커밋본 보기」(wt=0)로 보던 화면이면 그 뜻을 싣는다."""
    r = codeview.handle("/code/edge/main/blob/src/A.java", {})
    tag = '<script data-trace="/code/edge/main/trace/src/A.java">'
    assert tag + ui.TRACE_JS + "</script>" in r.body
    assert r.body.index(ui.BLOB_JS) < r.body.index(tag)
    r = codeview.handle("/code/edge/main/blob/src/A.java", {"wt": ["0"]})
    assert '<script data-trace="/code/edge/main/trace/src/A.java?wt=0">' in r.body
    assert ui.TRACE_JS in codeview.handle("/code/edge/main/blob/doc/r.md", {"v": ["src"]}).body
    assert ui.TRACE_JS not in codeview.handle("/code/edge/main/blob/doc/r.md", {}).body
    assert ui.TRACE_JS not in codeview.handle("/code/edge/main/blob/bin/blob.bin", {}).body
    assert ui.TRACE_JS not in ui.SHELL_JS_PARTS


def test_trace_js_key_mouse_and_fetch_contract():
    """키 가드는 BLOB_JS `e` 의 선례다 — 입력 칸·수정키·조합 중·g 무장(hk-g)이면 물러나고,
    가져갈 땐 stopImmediatePropagation(KEYS_JS 의 d·u 결정 행 키보다 먼저). 목록이 떠 있을 땐
    window 캡처로 BLOB_JS 의 캐럿 걷기보다 먼저 받는다. 받기(fetch)는 이 파일에만 산다."""
    js = ui.TRACE_JS
    for needle in ("if(e.defaultPrevented||e.isComposing)return;",
                   "if(e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;",
                   "input,textarea,select,[contenteditable]",
                   "if(document.body.classList.contains('hk-g'))return;",
                   "e.preventDefault();e.stopImmediatePropagation();",
                   "KeyD:'d',KeyR:'r',KeyI:'i',KeyU:'u'", "window._codeCaret",
                   "document.currentScript", "caretPositionFromPoint", "caretRangeFromPoint",
                   "'contextmenu'", "e.shiftKey||!matchMedia('(pointer:fine)').matches",
                   "sessionStorage", "history.pushState", "getAttribute('data-jump')",
                   "},true);", "document.addEventListener('wt:swapped',shut)"):
        assert needle in js, needle
    assert "fetch(" in js and "fetch(" not in ui.BLOB_JS
    keys = js.split("document.addEventListener('keydown',function(e){", 1)[1]
    assert keys.index("hk-g") < keys.index("e.stopImmediatePropagation()")
    assert "repeat" not in keys.split("\n")[1]          # 공통 가드에 e.repeat 금지(#717 durable)


def test_trace_js_carries_trhead_note_through_a_jump():
    """R-T3-1(컨트롤러 재정) — 브리프 원안은 `data-jump` 를 만나면 곧장 이동해 목록
    머리글(저장소 밖 부모·글자 일치·「커밋 기준」 같은 주석)을 대상이 하나뿐인 모든
    결과에서 버린다. 같은 파일 이동은 캐럿을 옮긴 직후 상태 줄로, 다른 파일 이동은
    sessionStorage `wd.trace.go` 의 `n` 필드로 넘겨 도착 화면(arrive)이 낸다."""
    js = ui.TRACE_JS
    for needle in ("root.querySelector('.trhead')", "head.textContent.trim()",
                   "go(j,note)", "function go(href,note){",
                   "JSON.stringify({p:u.pathname,l:n,n:note||''})",
                   "say(note||'');", "if(g.n)say(g.n);"):
        assert needle in js, needle


def test_trace_popup_css():
    rule = css_rule(ui.CSS, ".tracepop")
    assert "position:absolute" in rule and "z-index:45" in rule and "max-height:50vh" in rule
    assert "text-overflow:ellipsis" in css_rule(ui.CSS, ".tracepop .trtext")
    assert "color:var(--accent)" in css_rule(ui.CSS, ".codebar #codetrace")
    # 눈 게이트 ① — 본문 칼럼 폭 규칙 두 짝(`body >`·`body:has(.coderail) >`)이 목록을 뺀다.
    # `:has` 짝의 max-width:none 이 특이도로 이겨 목록 폭 상한을 지웠다(1440px 에서 2,121px).
    assert ui.CSS.count(":not(.peek):not(.tracepop){") == 2
    # 눈 게이트 ③ — 「파일명:줄」은 줄지 않고 디렉터리만 앞에서 준다(rtl + 안쪽 <bdi>)
    assert "display:flex" in css_rule(ui.CSS, ".tracepop .trpath")
    both = css_rule(ui.CSS, ".tracepop .trdir,.tracepop .trname")
    assert "direction:rtl" in both and "text-overflow:ellipsis" in both and "min-width:0" in both
    assert "flex:none" in css_rule(ui.CSS, ".tracepop .trname")


def test_trace_row_path_keeps_the_file_name_and_line_whole():
    """눈 게이트 ③ — 한 덩어리 끝 말줄임은 줄 번호부터 잘랐다. 경로는 디렉터리(`.trdir`,
    앞에서 준다)와 「파일명:줄」(`.trname`)로 나뉘고, 줄어든 경로의 전체는 title 이 싣는다.
    최상위 파일엔 디렉터리 토막이 없다. 글자는 모두 escape 한다."""
    got = codeview._trace_path(codetrace.Row("src/t/q&a.java", 7, "", (), False))
    assert got == ('<span class="trpath" title="src/t/q&amp;a.java:7">'
                   '<span class="trdir"><bdi>src/t/</bdi></span>'
                   '<span class="trname"><bdi>q&amp;a.java:7</bdi></span></span>')
    top = codeview._trace_path(codetrace.Row('Top".java', 3, "", (), False))
    assert 'class="trdir"' not in top and 'title="Top&quot;.java:3"' in top
    assert '<span class="trname"><bdi>Top&quot;.java:3</bdi></span>' in top


def test_trace_js_keeps_the_list_inside_the_code_pane_and_the_screen():
    """눈 게이트 ①② — 목록은 보이는 코드 칸 안에(폭 상한도 그 칸 폭) 서서 왼쪽 메뉴·트리와
    FAB 흰 판(.fab::before)을 비키고, 세로로는 화면 안에 든다(둘 다 모자라면 넓은 쪽에 높이를
    줄인다). 좌표 판정은 라이브 게이트 [19]·[20] 몫이고 여기선 글자만 잰다."""
    show = ui.TRACE_JS.split("function show(root,w){", 1)[1].split("\n  }", 1)[0]
    for needle in ("c=code.getBoundingClientRect()", "pop.style.maxWidth=", "pop.style.maxHeight=",
                   "Math.max(lo,Math.min(r.left,hi-pop.offsetWidth))", "h<=below?r.bottom+4:r.top-h-4"):
        assert needle in show, needle
    assert show.index("pop.style.maxWidth=") < show.index("pop.offsetHeight")   # 폭을 묶은 뒤 높이를 잰다


def test_code_screen_letters_yield_to_the_g_chord():
    """g 를 누른 뒤 1.5초(body.hk-g) 동안의 글자는 전역 화면 이동 몫이다(결정 749.7). 8097 실측
    (2026-09-24): 코드 화면이 g b·g e 를 늘, 커서가 있으면 g w·g o 도 가로챘다 — 인라인 처리기가
    KEYS_JS 보다 먼저 듣고 hk-g 를 안 봤다. 가드는 각 글자 갈래보다 **앞**, 화살표·Esc 갈래보다 뒤다."""
    guard = "document.body.classList.contains('hk-g')"
    main = ui.BLOB_JS.split("function walk(dir,count,shift)")[1]
    assert main.index("if(e.key==='Escape'&&!e.repeat){") < main.index(guard) \
        < main.index("if(kc==='e'&&!e.shiftKey&&!e.repeat){")
    sel = ui.BLOB_JS.split("선택 확장·축소(#717")[1]
    assert sel.index("if(!grow&&!back)return;") < sel.index(guard) < sel.index("if(grow?extend():shrink())")
    a = ui.ANNOT_JS.split("document.addEventListener('keydown',function(e){", 1)[1]
    assert a.index("if(e.key==='Enter'){") < a.index(guard) < a.index("if(k==='b'){")
    assert "(k==='b'||k==='o'||k==='.'||k===','))return;" in a
    assert guard in ui.TRACE_JS


# ── 지워진 가지로 가는 링크(이슈 #1324) ─────────────────────────────────────

def _follow(loc):
    path, _sep, query = loc.partition("?")
    return codeview.handle(path, urllib.parse.parse_qs(query))


def test_gone_ref_file_link_redirects_to_base_same_path_with_bar(repo, monkeypatch):
    """머지 뒤 지운 가지의 파일 링크 — base 가지의 같은 경로로 302, 질의(찾기 `f=`)는 실어 가고
    도착 화면 머리에 「지워졌다」 띠가 선다. 띠는 그 화면의 다른 링크로 번지지 않는다."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    r = codeview.handle("/code/edge/worktree-i1190-x/blob/src/A.java", {"f": ["get"]})
    assert r.code == 302
    loc = dict(r.headers)["Location"]
    assert loc == codeview.url("edge", "main", "blob", "src/A.java", gone="worktree-i1190-x", f=["get"])
    page = _follow(loc)
    assert page.code == 200 and 'class="gonebar"' in page.body
    assert "worktree-i1190-x" in page.body.split('class="gonebar"', 1)[1].split("</div>", 1)[0]
    assert page.body.count("gone=") == 0             # 머리의 기록·blame 링크엔 안 실린다


@pytest.mark.parametrize("action", ["log", "blame", "pick", "diff"])
def test_gone_ref_file_screens_all_redirect(repo, monkeypatch, action):
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    r = codeview.handle(f"/code/edge/gone-br/{action}/src/A.java", {})
    assert r.code == 302 and "/code/edge/main/" + action in dict(r.headers)["Location"]
    assert 'class="gonebar"' in _follow(dict(r.headers)["Location"]).body


def test_gone_ref_path_missing_on_base_is_404_with_changes_link(repo, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    r = codeview.handle("/code/edge/gone-br/blob/src/Nope.java", {})
    assert r.code == 404 and "src/Nope.java" in r.body
    assert codeview.url("edge", "main", "changes") in r.body


def test_gone_ref_keeps_404_for_scripts_and_search(repo, monkeypatch):
    """스크립트가 받는 요청(지문·조각)과 파일 화면이 아닌 동작은 옮기지 않는다 — wt.js 는
    지문 404 로 작업 트리가 사라진 것을 안다. base 자신이 없는 경우도 그대로 404 다."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    assert codeview.handle("/code/edge/gone-br/blob/src/A.java", {"wtfp": ["f"]}).code == 404
    assert codeview.handle("/code/edge/gone-br/diff/src/A.java", {"frag": ["1"]}).code == 404
    assert codeview.handle("/code/edge/gone-br/tree/src", {}).code == 404
    assert codeview.handle("/code/edge/gone-br", {}).code == 404
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "trunk")    # base 도 없다
    assert codeview.handle("/code/edge/gone-br/blob/src/A.java", {}).code == 404


def test_bad_ref_format_still_404_without_process_on_file_action(repo, monkeypatch):
    """형식 밖 ref 는 옮길 자리 판정 전에 git 0회로 404 다(base 존재 확인도 안 돈다)."""
    _forbid_subprocess(monkeypatch)
    r = codeview.handle("/code/edge/a..b/blob/src/A.java", {})
    assert r.code == 404 and "허용되지 않는 ref" in r.body


def test_wtgone_bar_only_when_worktree_is_really_gone(changes_wt):
    """`wtgone=1` 은 wt.js 가 지문 404 뒤 다시 열며 싣는다 — 작업 트리가 없으면 커밋본 띠,
    되살아나 있으면(작업 트리 보기) 띠를 안 낸다."""
    _repo, _work = changes_wt
    r = codeview.handle("/code/edge/main/blob/src/a.py", {"wtgone": ["1"]})
    assert r.code == 200 and "작업 트리가 지워졌다" in r.body
    r = codeview.handle("/code/edge/feat/blob/src/a.py", {"wtgone": ["1"]})
    assert r.code == 200 and 'class="gonebar"' not in r.body


def test_wt_js_reopens_once_on_fingerprint_404():
    js = open(os.path.join(os.path.dirname(codeview.__file__), "web", "wt.js"), encoding="utf-8").read()
    assert "r.status===404" in js and "wtGone()" in js
    assert "searchParams.set('wtgone','1')" in js and "searchParams.get('wtgone')" in js


def test_gonebar_has_a_style_rule():
    assert "var(--warn)" in css_rule(ui.CSS, ".gonebar")


def _stage_name(path, q=None):
    """요청 안에서 그 코드 화면을 지어 `data-stage-name`(폰 머리 뒤로 단추에 서는 이름)을 읽는다."""
    ui.set_request_path(path)
    try:
        r = codeview.handle(path, q or {})
    finally:
        ui.set_request_path(None)
    assert r.code == 200
    return re.search(r'<body[^>]* data-stage-name="([^"]*)"', r.body).group(1)


def test_search_screen_and_file_list_have_distinct_stage_names(repo):
    """이슈 #20682 F10 — 검색 화면과 저장소 파일 목록의 이름이 첫 화면의 「코드」와 겹치지 않는다. 폴더는 종전 이름이다."""
    label = ui.esc(config.MERGE_REPOS["edge"]["label"])
    assert _stage_name("/code/edge/main") == "코드 검색"
    assert _stage_name("/code/edge/main", {"q": ["getName"]}) == "코드 검색"
    assert _stage_name("/code/edge/main/tree") == label
    assert _stage_name("/code/edge/main/tree/src") == "트리"
