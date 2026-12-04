"""/code 좁힘 칸(`g`)이 통합검색 창의 경로 칸과 같은 경로 말 규칙(`codecache.path_scope`)을 쓴다(이슈 #1721).

창에서 코드 줄을 열어 /code 로 넘어가 같은 말로 다시 찾으면 같은 파일이 나와야 한다 — 대소문자를 안 가리고,
`{…}` 안 쉼표를 가르지 않고, 창 → /code 링크가 싣는 rg glob 꼴(`search._code_g`)도 같은 파일을 고른다."""
import os
import re
import urllib.parse

import pytest

import codecache
import codeview
import config
import search
from test_codecache import _g, _commit

J = "app/src/main/java/devicerelay"
FILES = {
    f"{J}/share/HoldService.java": "MARK\n",
    f"{J}/share/hold.xml": "MARK\n",
    "app/src/test/java/devicerelay/HoldTest.java": "MARK\n",
    "app/src/main/java/other/Other.java": "MARK\n",
    "app/src/main/resources/DeviceRelay/conf.yml": "MARK\n",
    "docs/devicerelay.md": "MARK\n",
    "docs/guide/x.java": "MARK\n",
}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    if not os.path.exists(codecache.RG):
        pytest.skip("rg 없음")
    path = tmp_path / "repo"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    _commit(path, "first", **FILES)
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return path


def _code_files(g, **extra):
    q = {"q": ["MARK"], **({"g": [g]} if g is not None else {}), **extra}
    body = codeview.handle("/code/edge/main/hits", q).body
    return sorted(p for p in FILES if f"blob/{urllib.parse.quote(p)}" in body or f"blob/{p}" in body)


def _window_files(g):
    s = codecache.path_scope(g)
    return sorted(p for p in FILES if s.match(p))


@pytest.mark.parametrize("g", ["DEVICERELAY", "devicerelay", "devicerelay/", "devicerelay/**", "**/*.{java,xml}",
                               "!docs/**", "DeviceRelay/SHARE/", "*.java, !**/test/**", "/docs"])
def test_code_g_picks_the_same_files_as_the_window(repo, g):
    """창의 경로 칸과 /code `g` 에 같은 말을 넣으면 같은 파일에서 찾는다."""
    want = _window_files(g)
    assert want, g                                   # 빈 집합끼리 같다는 것은 아무것도 못 잰다
    assert _code_files(g) == want


@pytest.mark.parametrize("g", ["DEVICERELAY", "devicerelay/", "**/*.{java,xml}", "!docs/**"])
def test_window_continue_link_form_picks_the_same_files(repo, g):
    """창 → /code 링크는 rg glob 꼴(`search._code_g`)을 싣는다 — 그 꼴도 사람이 친 말과 같은 파일을 고른다."""
    assert _code_files(search._code_g([g])) == _code_files(g) == _window_files(g)


def test_brace_comma_is_not_split():
    assert codeview._globs_param({"g": ["**/*.{java,xml}, !docs/**"]}) == ["**/*.{java,xml}", "!docs/**"]


def test_empty_g_keeps_rg_args(repo, monkeypatch):
    """경로가 비었으면 /code 의 rg 인자는 옛 그대로 — `-g` 는 우리 배제뿐, `--glob-case-insensitive` 없음."""
    seen = []
    real = codecache.subprocess.Popen

    def spy(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == codecache.RG:
            seen.append(list(cmd))
        return real(cmd, *a, **k)

    codeview.handle("/code/edge/main/hits", {"q": ["MARK"]})        # 스냅샷을 먼저 세운다
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    assert _code_files(None) == sorted(FILES)
    assert seen
    for cmd in seen:
        assert "--glob-case-insensitive" not in cmd
        gs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-g"]
        assert all(x.startswith("!/") for x in gs), gs


def test_bad_glob_says_so(repo):
    body = codeview.handle("/code/edge/main/hits", {"q": ["MARK"], "g": ["src/[ab"]}).body
    assert codecache.PATH_ERROR in body


def test_changed_scope_also_narrows_by_g(repo):
    """변경분(`ch=`)은 rg 에 파일 이름으로 가는데 rg 는 그 이름엔 `-g` 를 안 건다 — 좁힘이 거기서도 산다."""
    _g(repo, "branch", "base")
    _commit(repo, "second", **{f"{J}/share/hold.xml": "MARK 2\n", "docs/devicerelay.md": "MARK 2\n"})
    assert _code_files("DEVICERELAY/", ch=["base"]) == [f"{J}/share/hold.xml"]
    assert _code_files("*.java", ch=["base"]) == []


def test_folder_search_link_anchors_to_that_folder(repo):
    """「여기서 검색」 은 그 폴더 하나로 맨다 — 경로 말 규칙에서 앞 `/` 가 없으면 어느 깊이든이 된다."""
    t = codeview.handle(f"/code/edge/main/tree/docs", {}).body
    m = re.search(r'[?;]g=(%2F[^"&]+)', t)
    g = urllib.parse.unquote(m.group(1))
    assert g == "/docs/**"
    assert _code_files(g) == ["docs/devicerelay.md", "docs/guide/x.java"]
