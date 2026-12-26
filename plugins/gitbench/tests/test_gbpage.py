"""gbpage·plugin — 읽기 API(JSON), 가져오기 POST, 화면 머리, 등록(라우트·메뉴)."""
import ast
import contextlib
import importlib.util
import json
import os
import re
import sys
import urllib.parse

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)     # plugins/gitbench
sys.path.insert(0, _HERE)
sys.path.insert(0, _WD)         # 핵심 — 플러그인→핵심 import 는 허용

import gbgit  # noqa: E402
import gblock  # noqa: E402
import gbpage  # noqa: E402
import gbrepos  # noqa: E402
import gbwrite  # noqa: E402
import merge_worker  # noqa: E402
import plugin_registry  # noqa: E402
from gbfixture import (SOLO_KEY, add_solo, api_get, api_post, commit_file, fake_sessions, git,  # noqa: E402,F401
                       page_scene, remote_commit, remote_sha, scene, sha_of, world)
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)


@pytest.fixture(autouse=True)
def _reset_hook():
    yield
    gbgit.set_hook(None)


@pytest.fixture
def site(world, tmp_path, monkeypatch):
    """등록 저장소 `wd`(= clone) 하나와 작업 폴더 root(= tmp_path: seed·wt 가 w: 로 선다)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(gbrepos, "configured",
                        lambda: ({"wd": {"path": str(world.clone), "base": "main"}}, [str(tmp_path)]))
    return world


def _json(res):
    code, body, ctype = res
    assert ctype == "application/json; charset=utf-8"
    return code, json.loads(body)


def test_api_repos_lists_registered_then_workdirs(site, tmp_path):
    code, rows = _json(gbpage.api_get("/gitbench/api/repos", {}))
    assert code == 200
    assert all(set(r) == {"key", "name", "kind", "current", "dirty", "path", "sharesWith"} for r in rows)
    keys = [r["key"] for r in rows]
    assert keys[0] == "r:wd" and "w:seed" in keys
    by = {r["key"]: r for r in rows}
    assert by["r:wd"]["current"] == "main" and by["r:wd"]["dirty"] == 0
    assert by["r:wd"]["path"] == "~/clone"            # 홈은 "~" 로
    assert by["w:seed"]["kind"] == "w"
    # wt 는 등록 저장소 clone 의 linked worktree — 작업 폴더로 서지만 그 등록 저장소를 가리킨다. seed 는 따로 된 저장소
    assert by["w:wt"]["sharesWith"] == "r:wd" and by["w:seed"]["sharesWith"] is None and by["r:wd"]["sharesWith"] is None


def test_api_repos_one_broken_repo_does_not_blank_the_list(site, monkeypatch):
    real = gbgit.current

    def broken(path):
        if str(path).endswith("seed"):
            raise gbgit.GitError(500, "깨짐")
        return real(path)
    monkeypatch.setattr(gbgit, "current", broken)
    code, rows = _json(gbpage.api_get("/gitbench/api/repos", {}))
    assert code == 200
    by = {r["key"]: r for r in rows}
    assert by["w:seed"]["current"] is None and by["w:seed"]["dirty"] is None
    assert by["r:wd"]["current"] == "main"


def test_api_refs_log_commit_diff_roundtrip(site):
    code, refs = _json(gbpage.api_get("/gitbench/api/r%3Awd/refs", {}))   # 키의 ':' 는 %3A 로 와도 된다
    assert code == 200 and refs["current"] == "main"
    code, rows = _json(gbpage.api_get("/gitbench/api/r:wd/log", {"n": ["1"]}))
    assert code == 200 and len(rows) == 1
    sha = rows[0]["sha"]
    code, c = _json(gbpage.api_get(f"/gitbench/api/r:wd/commit/{sha}", {}))
    assert code == 200 and c["files"]
    code, d = _json(gbpage.api_get(f"/gitbench/api/r:wd/diff/{sha}", {"path": [c["files"][0]["path"]]}))
    assert code == 200 and ("diff" in d or "binary" in d)


def test_api_refs_unknown_repo_404(site):
    code, body = _json(gbpage.api_get("/gitbench/api/r:nope/refs", {}))
    assert (code, body) == (404, {"error": "저장소 없음"})


def test_api_unknown_action_404(site):
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/nothing", {}))
    assert code == 404 and "error" in body
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/diff", {}))     # sha 자리 없음
    assert code == 404


def test_api_log_bad_n_400_json(site):
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/log", {"n": ["abc"]}))
    assert code == 400 and body["error"]


def test_api_log_bad_ref_400(site):
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/log", {"ref": ["HEAD"]}))
    assert code == 400 and body["error"]


def test_api_error_output_is_cut(site, monkeypatch):
    def boom(path, **kw):
        raise gbgit.GitError(500, "실패", output="x" * 5000, current="main")
    monkeypatch.setattr(gbgit, "log", boom)
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/log", {}))
    assert code == 500 and len(body["output"]) == 2000 and body["current"] == "main"


def test_api_post_fetch_runs_under_lock(site, monkeypatch):
    calls = []

    @contextlib.contextmanager
    def fake_writing(repo, registered=None):
        calls.append(("enter", repo.key))
        try:
            yield
        finally:
            calls.append(("exit", repo.key))

    def fake_fetch(path, remote=None):
        calls.append(("fetch", remote))
        return {"ok": True, "output": ""}
    monkeypatch.setattr(gblock, "writing", fake_writing)
    monkeypatch.setattr(gbwrite, "fetch", fake_fetch)
    code, body = _json(gbpage.api_post("/gitbench/api/r:wd/fetch", {"token": ["T"], "remote": ["origin"]}))
    assert code == 200 and body["ok"] is True
    assert calls == [("enter", "r:wd"), ("fetch", "origin"), ("exit", "r:wd")]
    calls.clear()
    _json(gbpage.api_post("/gitbench/api/r:wd/fetch", {"token": ["T"]}))
    assert ("fetch", None) in calls                      # 원격을 안 주면 전체


def test_api_post_fetch_real_fetch_succeeds(site):
    code, body = _json(gbpage.api_post("/gitbench/api/w:seed/fetch", {}))
    assert code == 200 and body["ok"] is True


def test_api_post_fetch_409_when_busy(site):
    (site.seed / ".git" / "MERGE_HEAD").write_text("0" * 40 + "\n")
    code, body = _json(gbpage.api_post("/gitbench/api/w:seed/fetch", {}))
    assert code == 409 and "머지" in body["error"]


def test_api_post_unknown_repo_and_action(site):
    assert _json(gbpage.api_post("/gitbench/api/r:nope/fetch", {}))[0] == 404
    assert _json(gbpage.api_post("/gitbench/api/r:wd/delete", {}))[0] == 404
    assert _json(gbpage.api_post("/gitbench/api/r:wd/push/x", {}))[0] == 404


def test_page_has_token_meta_and_first_repo():
    html = gbpage.render_page({"repo": ["w:a"]}, "TOK")
    assert '<meta name="gb-token" content="TOK">' in html
    assert 'data-first-repo="w:a"' in html
    evil = gbpage.render_page({"repo": ['a"><b']}, 'T"K')
    assert 'content="T&quot;K"' in evil and 'data-first-repo="a&quot;&gt;&lt;b"' in evil
    assert "data-first-repo" not in gbpage.render_page({}, "TOK")


def _registered():
    # 이름 `plugin` 은 플러그인마다 있어 sys.modules 에 올리지 않고 경로로 읽는다
    spec = importlib.util.spec_from_file_location("wdplugin_gitbench_t", os.path.join(_PLUGIN, "plugin.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reg = plugin_registry.Reg("gitbench")
    mod.register(reg)
    return reg


def test_plugin_registers_routes_and_menu():
    reg = _registered()
    pages = {(p.method, p.path if isinstance(p.path, str) else None, p.kind) for p in reg.pages}
    assert ("GET", "/gitbench", "exact") in pages
    assert ("GET", "/gitbench/api/", "prefix") in pages
    post = [p for p in reg.pages if p.method == "POST"]
    assert len(post) == 1 and post[0].resp == "json" and post[0].max_bytes == 256 * 1024
    assert post[0].label == "/gitbench/api/w:x/fetch"
    pred = post[0].path
    for act in ("fetch", "push", "merge", "pull", "update-selected", "favorite", "delete-branch", "restore-branch"):
        assert pred(f"/gitbench/api/w:x/{act}") and pred(f"/gitbench/api/r%3Aedge/{act}"), act
    for act in ("delete", "restore", "favorites", "push-preview", "refs", "fetchx", "xfetch", "deleted",
                "delete-preview", "restore-preview", "delete-branchx"):
        assert not pred(f"/gitbench/api/w:x/{act}"), act
    for bad in ("/gitbench", "/gitbench/api/push", "/gitbench/api/w:x/y/push", "/gitbench/api/w:x/push/",
                "/gitbench/api//push", "/other/api/w:x/push"):
        assert not pred(bad), bad
    (m,) = reg.menus
    assert (m.group, m.path, m.label, m.icon, m.after) == ("/infra", "/gitbench", "Git", "commit", "/repos")
    # `/gitbench?repo=<키>` 는 첫 저장소다 — 사외 길의 탭 범위(`repo=`)로 읽히지 않게 SKIP 경로로 둔다(이슈 #20179 판 6)
    assert reg.scope_skips == ["/gitbench"]
    assert m.hotkey


def test_plugin_get_handlers_return_triples(site):
    reg = _registered()
    fns = {p.path: p.fn for p in reg.pages if p.method == "GET"}
    code, body, ctype = fns["/gitbench"]("/gitbench", {}, token="TOK")
    assert code == 200 and ctype is None and 'name="gb-token"' in body
    code, body, ctype = fns["/gitbench/api/"]("/gitbench/api/repos", {}, token="TOK")
    assert code == 200 and ctype.startswith("application/json")
    post = [p for p in reg.pages if p.method == "POST"][0]
    code, body, ctype = post.fn("/gitbench/api/w:seed/fetch", {"token": ["TOK"]}, token="TOK")
    assert code == 200 and ctype.startswith("application/json")


def test_gitbench_modules_do_not_import_config_or_ui():
    for name in ("gbgit.py", "gbwrite.py"):
        tree = ast.parse(open(os.path.join(_PLUGIN, name), encoding="utf-8").read())
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                mods.add(n.module.split(".")[0])
        assert not mods & {"config", "ui", "console"}, (name, mods)


# ── 화면(판 1 Task 6) 정적 그물 — 서버 글은 textContent 로만, 이 판에 없는 쓰기는 없고, 색은 토큰만, 아이콘은 폰트 안 이름만 ──
JS = os.path.join(_PLUGIN, "web", "gitbench.js")
CSS = os.path.join(_PLUGIN, "web", "gitbench.css")


def _src(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def test_js_never_puts_server_text_in_innerhtml():
    src = _src(JS)
    assert "innerHTML" not in src or all("innerHTML = ''" in l or 'innerHTML = ""' in l
                                         for l in src.splitlines() if "innerHTML" in l)
    assert "insertAdjacentHTML" not in src and "outerHTML" not in src and "document.write" not in src
    assert "textContent" in src                                       # 글은 이 길로 넣는다


def test_js_has_no_pan3_actions_yet():
    src = _src(JS)
    # 판 3 Task 6 부터 지우기·되살리기 주소가 있다 — 그러나 이 넷만. 그 밖의 `/delete…`·`/restore…`(원격 지우기 등)는 판 밖이다
    assert set(re.findall(r"'(/(?:delete|restore)[^'?]*)", src)) == {
        "/deleted", "/delete-preview", "/delete-branch", "/restore-preview", "/restore-branch"}
    # 사외 길 글은 쪽 속성에서 읽는다(글자를 싣지 않는다). 지운 기록을 팀 서버로 보내는 길은 판 밖이다
    for word in ("팀 서버", "git branch -D", "--force"):
        assert word not in src, word


def test_js_post_is_form_body_with_token_and_reads_meta():
    src = _src(JS)
    assert 'meta[name="gb-token"]' in src and "dataset.firstRepo" in src   # 속성 이름 글자는 쪽에 싣지 않는다(빈 repo 쪽 그물)
    assert "new URLSearchParams" in src and "token" in src
    assert "JSON.stringify" not in src                               # 쓰기 본문은 폼 꼴만


def test_js_phone_is_profile_query_only():
    src = _src(JS)
    assert src.count("matchMedia('(max-width:1179px) and (pointer:coarse)')") == 1
    assert "480" not in src                                          # 시안의 「폭 480 이하」는 넣지 않는다


def test_js_addresses_carry_base_and_encode_key():
    src = _src(JS)
    assert "WD_BASE" in src and "encodeURIComponent(" in src
    assert not re.search(r"""fetch\(\s*['"`]""", src)                # 주소는 접두를 붙인 변수로만


def _decl_blocks(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r":root\s*\{[^{}]*\}", "", css)                     # :root 블록은 값을 둬도 된다
    return re.findall(r"\{([^{}]*)\}", css)                           # 가장 안쪽 블록 = 선언


def test_css_uses_root_tokens_only():
    blocks = _decl_blocks(_src(CSS))
    assert blocks                                                    # 빈 파일이 통과하지 않게
    bad = [b for b in blocks if re.search(r"#[0-9a-fA-F]{3,8}\b", b) or re.search(r"\brgba?\(|\bhsla?\(", b)]
    assert bad == []


def test_css_body_14px_rows_32_and_48():
    css = _src(CSS)
    assert "font-size:calc(14px*var(--uz,1))" in css.replace(" ", "")
    assert "--gb-row:32px" in css.replace(" ", "") and "--gb-row:48px" in css.replace(" ", "")


def test_icons_in_js_are_in_subset():
    import icon_scan
    src = _src(JS)
    names = set(icon_scan.RE_CALL.findall(src)) | set(icon_scan.RE_MARKUP.findall(src))
    names |= set(icon_scan.RE_MARKUP.findall(_src(CSS)))
    assert {"cloud_download", "my_location", "refresh"} <= names     # 쓰는 이름을 실제로 뽑았다
    with open(icon_scan.MANIFEST, encoding="utf-8") as f:
        have = {l.strip() for l in f if l.strip()}
    assert names - have == set()
    # 스캐너는 `icon('이름')` 리터럴만 본다 — 변수·표로 넘긴 이름은 재생성에서 빠져 글자로 찍힌다
    calls = re.findall(r"\bicon\(\s*([^)\s,]*)", src)
    assert calls and all(re.fullmatch(r"'[a-z_][a-z_0-9]*'", c) for c in calls if c != "n"), calls
    assert {"download", "upload", "merge", "fast_forward", "more_horiz"} <= names   # 판 2 쓰기 단추·행 시트(더 보기는 more_horiz, 이슈 #20278 그물 ③)
    assert "star" in names                                            # 판 3 Task 5 — 즐겨찾기 별
    assert {"delete_outline", "restore", "tune", "difference"} <= names   # 판 3 Task 6 — 지우기·되살리기·보기 시트·행 메뉴 비교


def test_js_keeps_focused_input_and_waits_for_ime():
    """한글 조합(리뷰 Important 1) — 조합 중에는 거르지 않고 끝나면 한 번, 다시 그려도 초점 둔 칸 마디는 갈지 않는다."""
    src = _src(JS)
    assert "if (!ev.isComposing) onFilter(ev.target)" in src
    assert "addEventListener('compositionend', ev => onFilter(ev.target))" in src
    lines = [l for l in src.splitlines() if "replaceChildren(" in l]
    assert len(lines) == 1 and "keepLive(live, frag)" in lines[0], lines   # 뿌리를 통째로 가는 길은 칸을 못 살릴 때뿐
    assert "syncAttrs(keep, nKeep, i === op.length - 1 ? 'value' : null)" in src   # 칸의 값은 덮지 않는다


def test_js_next_page_failure_keeps_rows():
    src = _src(JS)
    assert "if (more) S.logMoreErr = e.message; else S.logErr = e.message;" in src
    assert "case 'relogmore'" in src


def test_api_log_control_char_filter_is_400_json(site):
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/log", {"q": ["a\x00b"]}))      # `?q=%00`
    assert code == 400 and body["error"]
    code, body = _json(gbpage.api_get("/gitbench/api/r:wd/log", {"author": ["\x00"]}))
    assert code == 400 and body["error"]


def test_js_fetch_shows_ok_false_as_failure():
    """가져오기 실패는 200 + {ok:false, output} 이다 — 던지는 길만 보면 실패가 「가져오기 끝」으로 보인다."""
    src = _src(JS)
    i = src.index("async function doFetch")
    body = src[i:src.index("// ── ref 트리", i)]
    assert "const res = await postForm(" in body
    assert "res && res.ok === false" in body
    j = body.index("res && res.ok === false")
    k = body.index("가져오기 끝")
    assert j < k, "ok:false 가름이 성공 글보다 앞이어야 한다"
    fail = body[j:k]
    assert "kind: 'bad'" in fail and "openDlg({ t: 'fetchfail'" in fail and "res.output" in fail
    assert "loadRefs()" in fail and "return;" in fail             # 일부만 받았을 수 있어 refs 는 다시 읽고, 성공 글로 흐르지 않는다


# ── 판 2 Task 7 — 막대 쓰기 단추와 push·머지·Pull 미리보기 상자(소스 글 단언) ──
def _fn(src, name, end=None):
    """`function name(` 부터 다음 최상위 `function `(또는 end) 앞까지 — 함수 몸 하나를 글로 자른다."""
    i = src.index("function " + name + "(")
    j = src.index(end, i) if end else src.find("\n  function ", i + 1)
    return src[i:j if j > 0 else len(src)]


def test_js_write_posts_send_expect_values():
    """실행 POST 는 미리보기 응답 값을 그대로 보낸다 — 서버가 잠금 안에서 다시 재 다르면 409(Review Focus 1)."""
    src = _src(JS)
    run = _fn(src, "runWrite")
    # 끝점 = 동작 이름(isWrite 가 OP_NAME 의 push·merge·pull 셋만 들인다) — 따옴표 안 경로 글자는 접두 그물이 잡는다(tests/test_base_path.py)
    assert "postForm(keyUrl() + '/' + d.t, fields)" in run and "!isWrite(d)" in run
    assert "const OP_NAME = { push: 'push', merge: '머지', pull: 'Pull' };" in src
    assert "'/push'" not in run and "'/merge'" not in run and "'/pull'" not in run
    assert "expectSha: pv.sha" in run and "branch: pv.branch" in run
    for k in ("expectInto: pv.into", "expectHead: pv.head", "expectFrom: pv.fromSha"):
        assert run.count(k) == 2, k                                  # 머지·pull 둘 다
    assert "from: pv.from" in run
    assert "postForm(" in run
    post = _fn(src, "postForm")
    assert "body.set('token', TOKEN)" in post and "body.append(k, v)" in post   # 되풀이 필드(Task 8 branches)도 폼 꼴
    # 끝나면 refs·log 를 다시 읽는다(성공·실패·409 모두)
    done = _fn(src, "afterWrite")
    assert "loadRefs()" in done and "loadLog()" in done and "loadRepos(true)" in done


def test_js_write_preview_addresses():
    src = _src(JS)
    pv = _fn(src, "loadPreview")
    assert "'/push-preview?branch=' + encodeURIComponent(" in pv
    assert "'/merge-preview?from=' + encodeURIComponent(" in pv
    assert "'/pull-preview'" in pv


def test_js_pull_fetches_upstream_remote_first():
    """Pull 상자는 upstream 의 원격만 먼저 가져온 뒤 미리보기를 연다 — pull-preview 는 스스로 가져오지 않는다(요약 §3.4)."""
    src = _src(JS)
    pv = _fn(src, "loadPreview")
    i, j = pv.index("'/fetch'"), pv.index("'/pull-preview'")
    assert i < j, "가져오기가 미리보기보다 먼저"
    rem = _fn(src, "upstreamRemote")
    assert "sort((a, b) => b.length - a.length)" in rem              # 가장 긴 원격 이름부터
    assert "startsWith(r + '/')" in rem
    assert "remote" in pv[:j] and "upstreamRemote(" in pv[:j]
    # 못 찾으면 원격 이름 없이(전체), 가져오기 실패는 미리보기를 막지 않고 펼친 줄로
    assert "if (rem) fields.remote = rem" in pv
    assert "가져오기 실패 — 아래 미리보기는 지금 가진 원격 정보 기준" in src


def test_js_relay_line_from_data_attr():
    """사외 길 줄(판단 18) — 쪽 속성에서 읽어 막대 아래(폰은 저장소 줄 아래) 한 번, 미리보기 안에서 되풀이하지 않음."""
    src = _src(JS)
    assert "root.dataset.relay" in src and "data-relay" not in src   # 속성 이름 글자는 쪽에 싣지 않는다(빈 쪽 그물)
    assert len(re.findall(r"(?<!function )relayLine\(\)", src)) == 2   # 그리는 자리 둘(정의 줄 빼고)
    desk, phone = _fn(src, "deskView"), _fn(src, "mBranches")
    assert "deskBar(), relayLine()" in desk
    assert "relayLine()" in phone and phone.index("class: 'mrepo'") < phone.index("relayLine()") < phone.index("class: 'macts'")
    assert "relayLine" not in _fn(src, "dlgModel")


def test_js_fetch_failure_title_differs_from_409():
    """git 이 가져오기를 거절(200 ok:false)하면 「가져오기 실패」, 409·400 처럼 하지 않은 것은 「가져오기 안 함」."""
    src = _src(JS)
    fetch = _fn(src, "doFetch")
    j = fetch.index("res && res.ok === false")
    assert "rejected: true" in fetch[j:fetch.index("return;", j)]
    model = _fn(src, "dlgModel")
    assert "d.rejected ? '가져오기 실패' : d.unknown ? '가져오기 결과를 모름' : '가져오기 안 함'" in model


def test_js_fetch_unknown_outcome_rereads_refs():
    """가져오기도 사외 길로 180초까지 돈다 — 0·5xx 는 「결과를 모른다」, 4xx 만 「안 함」, 어느 쪽이든 refs 를 다시 읽는다."""
    src = _src(JS)
    fetch = _fn(src, "doFetch")
    catch = fetch[fetch.index("} catch (e) {"):fetch.index("} finally {")]
    assert "const known = refused(e.status, e.body);" in catch
    assert "(known ? '가져오기 안 함: ' : '가져오기 결과를 모른다: ')" in catch
    assert "loadRefs();" in catch and "unknown: !known" in catch
    assert "가져오기가 끝났을 수도 있다. 다시 읽은 브랜치로 확인한다." in _fn(src, "dlgModel")


def test_js_filter_replaces_tab():
    """거르기 칸의 제어 문자(탭 등)는 보내기 전에 빈칸으로 — 서버는 제어 문자를 400 으로 돌린다."""
    src = _src(JS)
    ps = _fn(src, "logParams")
    assert "noCtl(S.msgQ)" in ps and "noCtl(S.auQ)" in ps
    fn = _fn(src, "noCtl")
    assert "c < 32 || c === 127 ? ' '" in fn


def test_js_write_bar_buttons_and_keys():
    """막대(판단 5): 가져오기 · Pull · Push · 머지 · 선택 업데이트, 글자 + 아이콘. 머지는 고른 ref 가 현재가 아닐 때만(판단 30).
    Push 는 트리에서 고른 로컬, 아니면 현재(판단 7). 폰 첫 쪽은 세 칸(판단 13). 키 l·p·m, 상자에서 Ctrl+Enter(판단 26)."""
    src = _src(JS)
    bar = _fn(src, "pullBtn") + _fn(src, "pushBtn") + _fn(src, "writeBtns")
    for a in ("'data-act': 'pull'", "'data-act': 'push'", "'data-act': 'merge'", "'data-act': 'upd'"):
        assert a in bar, a
    assert "icon('download'), 'Pull'" in bar and "icon('upload'), 'Push'" in bar and "icon('merge'), '머지'" in bar
    assert "icon('fast_forward'), '선택 업데이트'" in bar
    assert "disabled: !mf" in bar
    mf = _fn(src, "mergeFrom")
    assert "S.primary !== curFull()" in mf and "S.primary !== 'HEAD'" in mf
    pt = _fn(src, "pushTarget")
    assert "kindOf(S.primary) === 'local'" in pt and "curFull()" in pt
    phone = _fn(src, "mBranches")
    assert "fetchBtn(true), pullBtn(true), pushBtn(true)" in phone
    key = _fn(src, "onKey")
    assert "l: () => openWrite('pull')" in key
    assert "p: () => { const b = pushTarget(); if (b) openWrite('push', b); else note(NO_PUSH); }" in key
    assert "m: () => { const f = mergeFrom(); if (f) openWrite('merge', f); else note(NO_MERGE); }" in key
    assert "(ev.ctrlKey || ev.metaKey) && ev.key === 'Enter'" in key
    keys = _fn(src, "dlgModel")
    for row in ("k('l', ", "k('p', ", "k('m', ", "k('Ctrl+Enter', "):
        assert row in keys, row


def test_js_write_unknown_outcome_for_0_and_5xx():
    """사외 길은 응답 머리를 30초만 기다린다 — 180초까지 도는 쓰기가 504 로 끊겨도 실행은 끝났을 수 있다.
    「<동작> 안 함」은 4xx(서버가 실행 전에 거절)에만, 0·5xx 는 「결과를 모른다」와 다시 읽은 브랜치·로그로 확인하라는 줄."""
    src = _src(JS)
    assert "code >= 400 && code < 500" in _fn(src, "refused")
    res = _fn(src, "resultModel")
    i, j = res.index("if (err && !refused(err.code, err.body))"), res.index("' 안 함: '")
    assert i < j, "모름 가름이 「안 함」보다 먼저"
    unknown = res[i:j]
    assert "' 결과를 모른다: '" in unknown and "다시 읽은 브랜치와 커밋 로그로 확인한다" in unknown and "'repv'" in unknown
    assert "afterWrite();" in _fn(src, "runWrite")                  # 모를 때도 브랜치·로그를 다시 읽는다


def test_js_key_without_target_says_why():
    """p·m 은 셸 키를 가린다(판단 26) — 대상이 없으면 조용히 삼키지 않고 상태 줄에 까닭 한 줄."""
    src = _src(JS)
    assert "else note(NO_PUSH)" in src and "else note(NO_MERGE)" in src
    nt = _fn(src, "note")
    assert "const st = { kind: 'note', text, at: Date.now() };" in nt
    assert "later('note', 10000, () => { if (S.status === st) { S.status = null; render(); } });" in nt   # 제 타이머로 10초
    assert "icon('info', 's16')" in _fn(src, "statusIcon")


def test_desk_bar_one_line_groups():
    """판단 5 — 1280 에서 막대 한 줄. 왼쪽 묶음은 줄고(컨테이너 질의로 표지·낱말을 접음) 오른쪽 쓰기 단추는 줄지 않는다."""
    src, css = _src(JS), _src(CSS).replace(" ", "")
    bar = _fn(src, "deskBar")
    assert "h('div', { class: 'bl' }" in bar and "h('div', { class: 'br' }," in bar
    # 오른쪽 끝은 안전한 무리(단축키·가져오기) | 구분선 | 위험 무리(쓰기 넷) — 순서가 곧 Tab 차례(이슈 #20278 어긋남 31)
    assert bar.index("class: 'bsafe'") < bar.index("'data-act': 'keys'") < bar.index("fetchBtn(false)") < bar.index("class: 'brisk'") < bar.index("writeBtns()")
    assert ".gb-app.gb-brisk{padding-left:8px;border-left:1pxsolidvar(--border)}" in css
    assert ".gb-app.gb-br{display:flex;align-items:center;gap:8px;flex:none;" in css
    assert "container:gbleft/inline-size" in css and "@containergbleft(max-width:640px)" in css
    # 상태 글은 줄어 줄임표로(쓰기 단추 밑으로 밀리지 않게), 「가져온 지 N분」만 줄지 않는다(판단 29)
    assert ".gb-app.gb-bl.gb-stline{flex:01auto;min-width:0;overflow:hidden}" in css
    assert ".gb-app.gb-bl.gb-stline.gb-ago{flex:none}" in css
    assert "class: 'stline ago'" in _fn(src, "statusEl")


def test_js_write_dialog_shape():
    """상자(판단 15·17, 설계 5.2): 등록 저장소 두 줄 + 세션 노란 줄, 실행 단추 하나만 채움, 막힘 까닭은 그 바로 위.
    409 는 「<동작> 안 함: <error>」 + 「다시 미리보기」."""
    src = _src(JS)
    reg = _fn(src, "regLines")
    assert "머지 큐가 이 저장소의 기준 브랜치(" in reg and ")를 옮긴다. 실행하는 동안 머지 큐를 잠깐 멈춘다" in reg
    assert "머지 큐 지금: " in reg and "pv.registered" in reg
    assert "이 폴더에서 Claude 세션 " in reg and "pv.sessions >= 1" in reg and "icon('terminal')" in reg
    foot = _fn(src, "dlgEl")
    assert foot.index("class: 'why'") < foot.index("class: 'bts'")   # 막힘 까닭은 단추 바로 위
    assert src.count("'btn pri'") == 1                               # 채운 단추는 실행 하나(점검표 8)
    assert "runBtn(" in _fn(src, "dlgModel") and "runBtn(" not in _fn(src, "resultModel")   # 결과 상자는 채운 단추 0개
    res = _fn(src, "resultModel")
    assert "' 안 함: ' + err.msg" in res and "'repv'" in res and "다시 미리보기" in res
    assert "'running'" in src and "'loading'" in src and "'preview'" in src and "t: 'result'" in src
    assert "push 할 수 없음: " in src and "머지 할 수 없음: " in src and "Pull 할 수 없음: " in src


# ── 판 2 Task 8 — 여러 개 고르기와 선택 업데이트 결과(소스 글 단언) ──
def test_js_update_sends_only_visible_picked():
    """규칙 9(판단 9) — 보낼 것은 고른 것 ∩ 지금 그려진 로컬 행. 가려진 것은 확인 상자에 이름(최대 10개 + ` …`)으로 알리고
    보내지 않는다. 보낼 것이 0이면 실행 단추 없는 안내 상자만."""
    src = _src(JS)
    sd = _fn(src, "sendable")
    assert "visibleRows()" in sd and "S.picked" in sd and "kindOf(" in sd and "'local'" in sd
    assert "return { send, dropped }" in sd
    run = _fn(src, "runUpdate")
    assert "postForm(keyUrl() + '/update-selected', { branches: send })" in run   # branches 되풀이(postForm 이 배열을 되풀이)
    assert "const send = d.send.slice()" in run                     # 확인 상자에 보인 목록 그대로 — 실행 때 다시 고르지 않는다
    um = _fn(src, "updModel")
    assert "names.slice(0, 10).join(', ') + (names.length > 10 ? ' …' : '')" in _fn(src, "nameList")
    dl = _fn(src, "droppedLine")
    assert "nameList(d.dropped)" in dl and "는 보내지 않는다" in dl
    assert um.count("droppedLine(d)") == 2                           # 확인 상자와 안내 상자 둘 다
    i = um.index("if (!d.send.length)")
    guide = um[i:um.index("btns: [closeBtn()] };", i)]                 # 보낼 것 0 — 닫기 하나뿐인 안내 상자
    assert "먼저 트리에서 로컬 브랜치를 고른다" in guide and "runBtn(" not in guide
    assert "runBtn('업데이트 ' + d.send.length + '개', canRun(d))" in um   # 수리 1 — update-preview 가 막으면 꺼진다
    ou = _fn(src, "openUpdate")
    assert "const { send, dropped } = sendable()" in ou and "t: 'upd'" in ou


def test_js_switch_repo_clears_picked():
    src = _src(JS)
    sw = _fn(src, "switchRepo")
    assert "S.picked = new Set()" in sw and "S.anchor = null" in sw and "S.selMode = false" in sw
    # 사라진 ref 는 다시 읽을 때 고름에서 뺀다 — 가려진 것(dropped)으로 잘못 알리지 않게
    assert "S.picked.delete(id)" in _fn(src, "loadRefs")


def test_js_update_result_statuses():
    """판단 22 — 맨 위 다섯 상태 수, 표 넷 열(폰은 두 줄 행), 상태 = 색 + 아이콘 + 글. 출력 있는 행마다 접힌 「<이름> — git 출력」."""
    src = _src(JS)
    ic = _fn(src, "updIcon")
    for st, name in (("updated", "check_circle"), ("up-to-date", "remove"), ("ahead", "upload"),
                     ("diverged", "swap_vert")):
        assert f"if (st === '{st}') return icon('{name}', 's16');" in ic, st
    assert "return icon('skip_next', 's16');" in ic                  # 건너뜀과 모르는 상태
    assert "updated: '올림', 'up-to-date': '이미 최신', ahead: '앞섬', diverged: '갈라짐', skipped: '건너뜀'" in src
    lab = _fn(src, "updLabel")
    assert "r.status === 'updated' || r.status === 'ahead'" in lab and "r.count + '개'" in lab
    res = _fn(src, "updResultModel")
    assert "UPD_ST.filter(st => cnt[st])" in res                     # 맨 위 상태 수(0인 상태는 뺀다)
    for th in ("'브랜치'", "'결과'", "'sha 옛 · 새'", "'까닭'"):
        assert th in res, th
    assert "isPhone()" in res and "class: 'rcards'" in res and "class: 'rtab'" in res
    assert "r.output ? textFold(r.name + ' — git 출력', r.output) : null" in res
    assert "textFold('가져오기 출력', res.fetchOutput)" in res
    assert "icon('arrow_right_alt', 's16 arw')" in _fn(src, "shaCell") and "s8(r.oldSha)" in _fn(src, "shaCell")
    assert "wide: true" in res and ".gb-dlg.gb-wide{width:min(800px" in _src(CSS).replace(" ", "")


def test_js_update_unknown_outcome_and_refusal():
    """Task 7 의 가름을 선택 업데이트 POST 에도 — 4xx 만 「안 함」, 0·5xx 는 「결과를 모른다」. 결과 상자에 채운 단추 없음."""
    src = _src(JS)
    res = _fn(src, "updResultModel")
    i, j = res.index("if (err && !refused(err.code, err.body))"), res.index("'선택 업데이트 안 함: '")
    assert i < j
    assert "'선택 업데이트 결과를 모른다: '" in res[i:j] and "다시 읽은 브랜치로 확인한다" in res[i:j]
    assert "runBtn(" not in res and "btn('repv', '다시 미리보기')" in res
    run = _fn(src, "runUpdate")
    assert "afterWrite();" in run and "d.phase = 'running'" in run
    assert "if (S.dlg && S.dlg.t === 'upd') { runUpdate(); return; }" in _fn(src, "runWrite")   # Ctrl+Enter 도 같은 길
    act = _fn(src, "act")
    assert "if (d.t === 'upd' || d.t === 'updres') { openUpdate(); return; }" in act


def test_js_pick_by_click_and_keys():
    """데스크톱(판단 9) — Ctrl·⌘ 누르기는 넣고 빼기, Shift 는 그려진 행 순서의 범위, 키보드는 Space·Shift+위아래·Ctrl+위아래.
    막대 「선택 업데이트 N」, 키 u(판단 26)."""
    src = _src(JS)
    assert "if (ev.ctrlKey || ev.metaKey) { togglePick(id);" in src and "if (ev.shiftKey) { rangePick(id);" in src
    rp = _fn(src, "rangePick")
    assert "visibleRows()" in rp and "S.anchor" in rp and "Math.min(a, b), Math.max(a, b) + 1" in rp
    assert "startsWith('refs/')" in _fn(src, "pickable")
    key = _fn(src, "onKey")
    assert "u: () => openUpdate()" in key
    assert "k === ' '" in key and "togglePick(id)" in key and "ev.shiftKey" in key and "rangePick(nx)" in key
    bar = _fn(src, "writeBtns")
    assert "const n = pickedLocals().length" in bar and "disabled: !S.key || !n" in bar
    assert "n ? h('span', { class: 'cnt num' }, n99(n)) : null" in bar
    keys = _fn(src, "dlgModel")
    for row in ("k('u', ", "k('Space', ", "k('Ctrl·⌘+누르기', ", "k('Shift+위 · 아래', "):
        assert row in keys, row
    css = _src(CSS).replace(" ", "")
    assert ".gb-app.gb-tr.gb-pri{box-shadow:inset2px00var(--accent)}" in css   # 기준 행은 띠, 고른 행은 바탕


def test_js_phone_select_mode():
    """폰(판단 10) — 행 시트 「고르기」로 고르기 모드. 행 누름이 고름(로컬만), 머리는 「고르는 중 · N개」와 닫기,
    하단 탭 자리를 고르기 줄이 빌린다. 고르기 중에는 길게 누르기 시트를 열지 않는다. 채운 단추는 늘지 않는다."""
    src = _src(JS)
    row = _fn(src, "rowModel")
    assert "'data-act': 'selmode'" in row and "'여럿 고르기'" in row   # 판단 10 의 행 시트 이름
    act = _fn(src, "act")
    assert "case 'selmode':" in act and "case 'selcancel':" in act
    pv = _fn(src, "phoneView")
    assert "S.selMode" in pv and "'고르는 중 · '" in pv and "class: 'selbar'" in pv and "'data-act': 'upd'" in pv
    assert "if (S.selMode) { if (kindOf(id) === 'local') togglePick(id); render(); return; }" in src
    assert "if (!isPhone() || S.dlg || S.selMode ||" in src            # 길게 누르기 막음
    assert src.count("'btn pri'") == 1
    css = _src(CSS).replace(" ", "")
    assert ".gb-selbar{position:fixed;left:0;right:0;bottom:0;" in css


def test_js_update_confirm_reads_update_preview():
    """수리 1 — 확인 상자는 update-preview 를 읽어 등록 저장소 두 줄(설계 5.2·판단 17)과 세션 노란 줄(규칙 12)을 다른 미리보기와
    같은 regLines 로 보인다. 미리보기를 못 읽거나 막혔으면 실행 단추를 끈다. 보낼 것이 0이면 부르지 않는다."""
    src = _src(JS)
    ou = _fn(src, "openUpdate")
    assert "phase: send.length ? 'loading' : 'guide'" in ou and "if (send.length) loadUpdatePreview(d)" in ou
    lp = _fn(src, "loadUpdatePreview")
    assert "call(keyUrl() + '/update-preview')" in lp and "d.phase = 'preview'" in lp
    um = _fn(src, "updModel")
    assert "regLines(d.pv)" in um and "pendingModel(d, title, null)" in um
    assert "runBtn('업데이트 ' + d.send.length + '개', canRun(d))" in um
    assert "'선택 업데이트 할 수 없음: '" in um
    assert "d.t === 'upd' ? d.pv.canUpdate" in _fn(src, "canRun")
    run = _fn(src, "runUpdate")
    assert "d.phase !== 'preview' || !canRun(d)" in run


def test_js_group_entry_and_pick_incoming():
    """수리 1 — 판단 10 둘째 입구(로컬 묶음 머리 「업데이트할 것 고르기」)와 판단 11 「들어올 것 있는 로컬 모두 고르기」
    (데스크톱은 보기 메뉴, 폰은 고르기 줄 「들어올 것 모두」). 다른 작업 폴더에서 체크아웃된 것은 뺀다."""
    src = _src(JS)
    row = _fn(src, "rowEl")
    assert "'업데이트할 것 고르기'" in row and "r.id === 'g:local'" in row and "'data-act': 'selmode'" in row
    inc = _fn(src, "pickIncoming")
    assert "l.behind > 0 && !l.worktree" in inc
    assert "'들어올 것 있는 로컬 모두 고르기'" in _fn(src, "viewMenu")
    assert "icon('tune')" in _fn(src, "treePane") and "'data-act': 'viewmenu'" in _fn(src, "treePane")
    assert "'들어올 것 모두'" in _fn(src, "phoneView") and "'data-act': 'selbehind'" in _fn(src, "phoneView")
    act = _fn(src, "act")
    assert "case 'selbehind': pickIncoming();" in act


def test_js_phone_back_ends_select_mode():
    """수리 1 — 고르기 모드 동안 기기 뒤로는 쪽을 떠나지 않고 모드를 끝낸다. 커밋 쪽에서 들어오면 쌓인 gb:2 기록을 history.go 로 걷은 뒤
    sel 기록을 얹는다(popTo 로 화면만 줄이면 낡은 gb:2 가 남아 첫 뒤로가 아무 일도 안 한다)."""
    src = _src(JS)
    ent = _fn(src, "enterSel")
    assert "history.pushState(Object.assign({}, history.state, { gb: 1, sel: 1 }), '')" in ent
    act = _fn(src, "act")
    sel = act[act.index("case 'selmode':"):act.index("case 'selcancel':")]
    assert "history.go(1 - S.stack.length)" in sel and "popTo(1)" not in sel
    pop = src[src.index("window.addEventListener('popstate'"):]
    pop = pop[:pop.index("});") + 3]
    assert "S.selMode && !(ev.state && ev.state.sel)" in pop and "S.selPending" in pop
    assert "history.back()" in _fn(src, "dropSelEntry")


def test_css_narrow_mouse_window_stacks_panes():
    """마우스 창 768 미만은 세 칸을 쌓고 600 미만은 커밋 행을 두 줄로(이슈 #20503) — 트리 240 옆이면 390 에서 제목 칸이 0px 이다.
    1180 미만 두 칸 규칙과 선택자 무게가 같으므로 그 뒤에 와야 이긴다."""
    css = _src(CSS).replace(" ", "")
    two, one, row = (css.index("@media(max-width:1179px){"), css.index("@media(max-width:767px){"),
                     css.index("@media(max-width:599px){\n.gb-app.gb-desktable.gb-log"))
    assert two < one < row
    assert "{height:auto;grid-template-columns:minmax(0,1fr);grid-template-rows:none}" in css[one:row]
    assert ".gb-app.gb-desktable.gb-logtr.gb-rtd:first-child{grid-column:1/-1}" in css[row:]
    # 쌓으면 상세가 화면 아래 밖이다 — 커밋을 누를 때 스크립트가 같은 폭에서 상세 머리를 들인다
    assert _src(JS).count("matchMedia('(max-width:767px)')") == 1


def test_css_result_column_ellipsis():
    """수리 1 — 결과 열(120px)에 「올림 1234개」 같은 긴 수가 넘치지 않게 줄임표(전체 글은 title)."""
    src, css = _src(JS), _src(CSS).replace(" ", "")
    st = _fn(src, "updState")
    assert "title: updLabel(r)" in st and "h('span', { class: 'ell' }, updLabel(r))" in st
    assert ".gb-app.gb-rtabtd.gb-rst{max-width:100%;min-width:0}" in css


# ── 판 2 Task 6 — 미리보기·실행 라우트, 등록 저장소 머지 큐 줄, 세션 수, 사외 길 ──
R = "/gitbench/api/r:edge"
W = "/gitbench/api/w:wt"                  # r:edge 의 linked worktree — 쓰기·미리보기는 r:edge 의 머지 큐 줄을 따른다
SW = "/gitbench/api/" + SOLO_KEY          # 등록 저장소와 상관없는 작업 폴더(add_solo)
QUEUE_BUSY = "머지 큐가 이 저장소를 쓰는 중 — 잠시 뒤 다시"


def test_api_push_preview_and_post_roundtrip(page_scene):
    s = page_scene
    sha = commit_file(s.env, s.work, "p.txt", "to push")
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/main")
    assert code == 200
    assert p["branch"] == "refs/heads/main" and p["sha"] == sha and p["canPush"] is True
    assert p["pushTo"] == "origin/main" and p["ahead"] == 1 and [c["subject"] for c in p["commits"]] == ["to push"]
    assert p["sessions"] == 0
    assert p["registered"] == {"base": "main", "mergeQueueBusy": False}
    code, r = api_post(f"{R}/push", {"branch": "refs/heads/main", "expectSha": p["sha"]})
    assert code == 200 and r["ok"] is True and r["pushTo"] == "origin/main"
    assert remote_sha(s, "refs/heads/main") == sha
    # 짧은 이름·빠진 값은 400
    code, body = api_get(f"{R}/push-preview", branch="main")
    assert code == 400 and body["error"] == "로컬 브랜치 전체 이름(refs/heads/…)만 받음"
    assert api_get(f"{R}/push-preview")[0] == 400
    code, body = api_post(f"{R}/push", {"branch": "refs/heads/main"})
    assert code == 400 and body["error"] == "expectSha 가 필요함"
    # 등록 저장소와 상관없는 작업 폴더는 registered 가 null, 등록 저장소의 linked worktree(w:wt)는 그 저장소 줄
    add_solo(s)
    code, p = api_get(f"{SW}/push-preview", branch="refs/heads/wtbranch")
    assert code == 200 and p["registered"] is None and p["newUpstream"] is True
    code, p = api_get(f"{W}/push-preview", branch="refs/heads/wtbranch")
    assert code == 200 and p["registered"] == {"base": "main", "mergeQueueBusy": False} and p["newUpstream"] is True


def test_post_push_stale_preview_409_keeps_remote(page_scene):
    """Review Focus 1 — 미리보기를 열어 둔 사이 브랜치가 옮겨지면 실행은 409 와 지금 sha, 원격은 그대로."""
    s = page_scene
    before = remote_sha(s, "refs/heads/main")
    commit_file(s.env, s.work, "p.txt", "first")
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/main")
    assert code == 200 and p["canPush"] is True
    moved = commit_file(s.env, s.work, "p.txt", "second")          # 다른 창·세션이 옮김
    code, body = api_post(f"{R}/push", {"branch": "refs/heads/main", "expectSha": p["sha"]})
    assert code == 409
    assert body["error"] == "미리보기 뒤에 브랜치가 바뀜 — 다시 미리보기 하세요" and body["current"] == moved
    assert remote_sha(s, "refs/heads/main") == before


def test_api_merge_and_pull_roundtrip(page_scene):
    s = page_scene
    feature = sha_of(s, "refs/heads/feature")
    code, m = api_get(f"{R}/merge-preview", **{"from": "refs/heads/feature"})
    assert code == 200 and m["canMerge"] is True and m["fastForward"] is True and m["fromSha"] == feature
    assert m["sessions"] == 0 and m["registered"] == {"base": "main", "mergeQueueBusy": False}
    code, r = api_post(f"{R}/merge", {"from": "refs/heads/feature", "expectInto": m["into"],
                                      "expectHead": m["head"], "expectFrom": m["fromSha"]})
    assert code == 200 and r["ok"] is True and r["newHead"] == feature
    assert sha_of(s, "HEAD") == feature
    # pull — 원격 side 에 새 커밋, 그 원격만 가져온 뒤 미리보기 → 실행
    git(s.env, s.work, "checkout", "-q", "side")
    up = remote_commit(s, "side", "s2.txt", "side remote")
    assert api_post(f"{R}/fetch", {"remote": "origin"})[0] == 200
    code, p = api_get(f"{R}/pull-preview")
    assert code == 200 and p["pull"] is True and p["canMerge"] is True and p["fromSha"] == up
    assert p["sessions"] == 0 and p["registered"]["mergeQueueBusy"] is False
    code, r = api_post(f"{R}/pull", {"expectInto": p["into"], "expectHead": p["head"], "expectFrom": p["fromSha"]})
    assert code == 200 and r["ok"] is True and sha_of(s, "HEAD") == up
    assert api_post(f"{R}/pull", {"expectInto": "side"})[0] == 400          # 빠진 기대값


def test_merge_from_must_be_full_ref_400(page_scene):
    """짧은 이름은 같은 이름 태그를 조용히 고를 수 있다 — 머지의 from 은 `refs/` 전체 이름만(설계 5.1)."""
    s = page_scene
    head = sha_of(s, "HEAD")
    feature = sha_of(s, "refs/heads/feature")
    for bad in ("feature", "origin/feature", "v1", "--abort", None):
        code, body = api_get(f"{R}/merge-preview", **{"from": bad})
        assert code == 400 and body["error"], bad
        code, body = api_post(f"{R}/merge", {"from": bad, "expectInto": "main", "expectHead": head,
                                             "expectFrom": feature})
        assert code == 400 and body["error"], bad
    assert sha_of(s, "HEAD") == head


def test_post_update_selected_repeated_branches(page_scene, monkeypatch):
    s = page_scene
    up = remote_commit(s, "feature", "feat.txt", "remote")
    seen = []
    real = gbwrite.update_selected

    def spy(path, branches):
        seen.append(list(branches))
        return real(path, branches)
    monkeypatch.setattr(gbwrite, "update_selected", spy)
    # 콘솔 어댑터와 같이 parse_qs 로 — 같은 이름 되풀이는 목록, 빈 값은 빠진다
    raw = ("token=T&branches=refs%2Fheads%2Ffeature&branches=&branches=refs%2Fheads%2Ffeature"
           "&branches=refs%2Fheads%2Fside")
    code, res = _json(gbpage.api_post(f"{R}/update-selected", urllib.parse.parse_qs(raw)))
    assert code == 200
    assert seen == [["refs/heads/feature", "refs/heads/feature", "refs/heads/side"]]
    assert [r["branch"] for r in res["results"]] == ["refs/heads/feature", "refs/heads/side"]
    by = {r["name"]: r for r in res["results"]}
    assert by["feature"]["status"] == "updated" and by["feature"]["newSha"] == up
    assert by["side"]["status"] == "up-to-date"
    assert "fetchOutput" in res


def test_post_update_selected_input_checked_before_lock(page_scene, monkeypatch):
    """잘못된 본문은 잠금을 잡기 전에 400 — 쓰기 잠금·머지 워커 락을 건드리지 않는다."""
    entered = []

    @contextlib.contextmanager
    def fake_writing(repo):
        entered.append(repo.key)
        yield
    monkeypatch.setattr(gblock, "writing", fake_writing)
    for fields in ({}, {"branches": ["main"]}, {"branches": ["refs/heads/nope"]}, {"branches": ["refs/tags/v1"]}):
        code, body = api_post(f"{R}/update-selected", fields)
        assert code == 400 and body["error"], fields
    assert entered == []


def test_post_update_selected_cuts_each_row_output(page_scene, monkeypatch):
    def fake(path, branches):
        return {"results": [{"branch": b, "name": b[11:], "status": "skipped", "output": "x" * 5000}
                            for b in branches] + [{"branch": "refs/heads/q", "status": "updated"}],
                "fetchOutput": "y" * 5000}
    monkeypatch.setattr(gbwrite, "update_selected", fake)
    code, res = api_post(f"{R}/update-selected", {"branches": ["refs/heads/feature", "refs/heads/side"]})
    assert code == 200
    assert [len(r.get("output", "")) for r in res["results"]] == [2000, 2000, 0]
    assert len(res["fetchOutput"]) == 2000


def test_preview_carries_sessions(page_scene, monkeypatch):
    s = page_scene
    fake_sessions(monkeypatch, s.work)
    commit_file(s.env, s.work, "p.txt", "to push")
    assert api_get(f"{R}/push-preview", branch="refs/heads/main")[1]["sessions"] == 1
    assert api_get(f"{R}/merge-preview", **{"from": "refs/heads/feature"})[1]["sessions"] == 1
    assert api_get(f"{R}/pull-preview")[1]["sessions"] == 1
    assert api_get(f"{W}/push-preview", branch="refs/heads/wtbranch")[1]["sessions"] == 0   # 옆 폴더는 안 셈

    import sessguard

    def boom(*a, **k):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", boom)
    assert api_get(f"{R}/pull-preview")[1]["sessions"] is None          # 모름


def test_update_preview_sessions_and_registered(page_scene, monkeypatch):
    """선택 업데이트 확인 상자의 머리 줄(규칙 12·판단 17) — 읽기만 하는 GET. 세션 수와 등록 저장소 줄을 다른 미리보기와 같은 꼴로."""
    s = page_scene
    head = sha_of(s, "HEAD")
    code, r = api_get(f"{R}/update-preview")
    assert code == 200 and r["sessions"] == 0
    assert r["registered"] == {"base": "main", "mergeQueueBusy": False}
    assert r["canUpdate"] is True and r["reason"] is None and r["busy"] is None
    fake_sessions(monkeypatch, s.work)
    assert api_get(f"{R}/update-preview")[1]["sessions"] == 1
    code, w = api_get(f"{W}/update-preview")
    assert code == 200 and w["registered"] == {"base": "main", "mergeQueueBusy": False} and w["sessions"] == 0   # 옆 폴더는 안 셈
    add_solo(s)
    code, w = api_get(f"{SW}/update-preview")
    assert code == 200 and w["registered"] is None and w["sessions"] == 0
    assert sha_of(s, "HEAD") == head                                    # 아무것도 바꾸지 않는다
    assert api_get(f"{R}/update-preview/x")[0] == 404


def test_update_preview_busy_and_merge_queue(page_scene):
    s = page_scene
    add_solo(s)
    held = merge_worker.acquire_lock("edge")
    assert held is not None
    try:
        code, r = api_get(f"{R}/update-preview")
        assert code == 200 and r["registered"]["mergeQueueBusy"] is True
        assert r["canUpdate"] is False and r["reason"] == QUEUE_BUSY
        code, w = api_get(f"{W}/update-preview")                       # 공통 폴더를 나누는 작업 폴더는 같이 막힘
        assert w["canUpdate"] is False and w["reason"] == QUEUE_BUSY and w["registered"]["mergeQueueBusy"] is True
        assert api_get(f"{SW}/update-preview")[1]["canUpdate"] is True  # 상관없는 작업 폴더는 영향 없음
    finally:
        held.close()
    lock = os.path.join(git(s.env, s.work, "rev-parse", "--absolute-git-dir"), "index.lock")
    open(lock, "w").close()
    try:
        code, r = api_get(f"{R}/update-preview")
        assert code == 200 and r["canUpdate"] is False and r["reason"].startswith("쓰기 거부: ")
    finally:
        os.remove(lock)


def test_merge_queue_busy_values(page_scene):
    s = page_scene
    reg = gbpage._lookup("r:edge")
    assert gblock.merge_queue_busy(reg) is False
    assert gblock.merge_queue_busy(gbpage._lookup("w:wt")) is None
    assert gblock.merge_queue_busy(gbrepos.Repo("r:bad key", "bad key", "r", s.work, "main")) is None
    held = merge_worker.acquire_lock("edge")
    try:
        assert gblock.merge_queue_busy(reg) is True
    finally:
        held.close()
    assert gblock.merge_queue_busy(reg) is False             # 잡아 본 락은 곧 놓았다
    again = merge_worker.acquire_lock("edge")
    assert again is not None
    again.close()


def test_preview_registered_repo_merge_queue_busy_disables(page_scene):
    """Review Focus 2 — 머지 큐가 등록 저장소를 쥔 동안 미리보기는 실행 단추를 미리 끈다. 작업 폴더는 영향 없음.
    락을 잡기 전에 Pull 할 것을 만들어 두고 실행할 수 있음(True)을 먼저 보인다 — 아니면 꺼진 단추가 락 때문인지 알 수 없다."""
    s = page_scene
    add_solo(s)
    git(s.env, s.work, "checkout", "-q", "-b", "mine")
    commit_file(s.env, s.work, "p.txt", "to push")                  # 올릴 것 — main 은 원격만 앞서 Pull 할 것을 둔다
    git(s.env, s.work, "checkout", "-q", "main")
    remote_commit(s, "main", "nf.txt", "remote nf")
    git(s.env, s.work, "fetch", "-q", "origin")
    code, pl = api_get(f"{R}/pull-preview")
    assert code == 200 and pl["canMerge"] is True and pl["registered"]["mergeQueueBusy"] is False
    held = merge_worker.acquire_lock("edge")
    assert held is not None
    try:
        code, p = api_get(f"{R}/push-preview", branch="refs/heads/mine")
        assert code == 200 and p["registered"] == {"base": "main", "mergeQueueBusy": True}
        assert p["canPush"] is False and p["reason"] == QUEUE_BUSY
        code, m = api_get(f"{R}/merge-preview", **{"from": "refs/heads/feature"})
        assert m["registered"]["mergeQueueBusy"] is True and m["canMerge"] is False and m["reason"] == QUEUE_BUSY
        code, pl = api_get(f"{R}/pull-preview")
        assert pl["registered"]["mergeQueueBusy"] is True and pl["canMerge"] is False and pl["reason"] == QUEUE_BUSY
        code, w = api_get(f"{W}/push-preview", branch="refs/heads/wtbranch")        # 등록 저장소의 linked worktree
        assert w["registered"] == {"base": "main", "mergeQueueBusy": True}
        assert w["canPush"] is False and w["reason"] == QUEUE_BUSY
        code, w = api_get(f"{SW}/push-preview", branch="refs/heads/wtbranch")       # 상관없는 작업 폴더
        assert w["registered"] is None and w["canPush"] is True
    finally:
        held.close()
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/mine")
    assert p["registered"]["mergeQueueBusy"] is False and p["canPush"] is True
    code, pl = api_get(f"{R}/pull-preview")
    assert pl["canMerge"] is True


def test_preview_permanent_reason_wins_over_merge_queue_busy(page_scene):
    """이미 막힌 계획의 영구 까닭(`--no-commit` 설정)은 「잠시 뒤」 안내로 덮이지 않는다 — 기다려도 안 풀린다.
    머지 큐 줄(`mergeQueueBusy`)은 그 옆에 따로 채운다. 작업대 자신의 쓰기 중(`own_write_busy`)도 같다."""
    s = page_scene
    git(s.env, s.work, "config", "branch.main.mergeoptions", "--no-commit")
    remote_commit(s, "main", "nf.txt", "remote nf")
    git(s.env, s.work, "fetch", "-q", "origin")
    held = merge_worker.acquire_lock("edge")
    assert held is not None
    try:
        code, pl = api_get(f"{R}/pull-preview")
        assert code == 200 and pl["canMerge"] is False and "--no-commit" in pl["reason"]
        assert "잠시 뒤" not in pl["reason"]
        assert pl["registered"] == {"base": "main", "mergeQueueBusy": True}
    finally:
        held.close()
    with gblock.writing(gbpage._lookup("r:edge")):
        code, pl = api_get(f"{R}/pull-preview")
        assert pl["canMerge"] is False and "--no-commit" in pl["reason"] and pl["reason"] != gblock.WRITE_BUSY
        assert pl["registered"] == {"base": "main", "mergeQueueBusy": None}


def test_preview_during_own_write_says_workbench_busy(page_scene):
    """작업대의 다른 쓰기가 등록 저장소를 쥔 동안(머지 워커 락도 그 쓰기가 쥠) 미리보기는 「머지 큐가 쓰는 중」이
    아니라 작업대 자신의 사유를 싣고, 머지 큐 줄은 모름(None)이다. 작업 폴더도 같은 사유로 끈다."""
    s = page_scene
    add_solo(s)
    commit_file(s.env, s.work, "p.txt", "to push")
    with gblock.writing(gbpage._lookup("r:edge")):
        code, p = api_get(f"{R}/push-preview", branch="refs/heads/main")
        assert code == 200 and p["canPush"] is False and p["reason"] == gblock.WRITE_BUSY
        assert p["registered"] == {"base": "main", "mergeQueueBusy": None}
        code, u = api_get(f"{R}/update-preview")
        assert u["canUpdate"] is False and u["reason"] == gblock.WRITE_BUSY
        code, w = api_get(f"{W}/push-preview", branch="refs/heads/wtbranch")   # 공통 폴더를 나누는 작업 폴더도 같은 사유
        assert w["canPush"] is False and w["reason"] == gblock.WRITE_BUSY
        assert w["registered"] == {"base": "main", "mergeQueueBusy": None}
        code, w = api_get(f"{SW}/push-preview", branch="refs/heads/wtbranch")
        assert w["canPush"] is True                                   # 상관없는 폴더는 영향 없음
    with gblock.writing(gbpage._lookup("w:wt")):
        code, w = api_get(f"{W}/push-preview", branch="refs/heads/wtbranch")
        assert w["canPush"] is False and w["reason"] == gblock.WRITE_BUSY
        assert w["registered"] == {"base": "main", "mergeQueueBusy": None}
    code, p = api_get(f"{R}/push-preview", branch="refs/heads/main")
    assert p["canPush"] is True and p["registered"]["mergeQueueBusy"] is False


def test_post_registered_repo_409_while_merge_lock_held(page_scene):
    """Review Focus 2 — 그래도 POST 면 409 이고 원격·HEAD 그대로. 등록 저장소의 linked worktree(w:wt)도 같은 락이라 409,
    상관없는 작업 폴더 push 는 된다."""
    s = page_scene
    _, swt = add_solo(s)
    sha = commit_file(s.env, s.work, "p.txt", "to push")
    before = remote_sha(s, "refs/heads/main")
    head = sha_of(s, "HEAD")
    held = merge_worker.acquire_lock("edge")
    assert held is not None
    try:
        code, body = api_post(f"{R}/push", {"branch": "refs/heads/main", "expectSha": sha})
        assert code == 409 and body["error"] == QUEUE_BUSY
        code, body = api_post(f"{R}/merge", {"from": "refs/heads/feature", "expectInto": "main",
                                             "expectHead": head, "expectFrom": sha_of(s, "refs/heads/feature")})
        assert code == 409 and body["error"] == QUEUE_BUSY
        code, body = api_post(f"{R}/pull", {"expectInto": "main", "expectHead": head, "expectFrom": head})
        assert code == 409 and body["error"] == QUEUE_BUSY
        code, body = api_post(f"{R}/update-selected", {"branches": ["refs/heads/feature"]})
        assert code == 409 and body["error"] == QUEUE_BUSY
        assert remote_sha(s, "refs/heads/main") == before and sha_of(s, "HEAD") == head
        wt = sha_of(s, "HEAD", s.wt)                                # 등록 저장소의 linked worktree 도 그 락을 기다린다
        code, body = api_post(f"{W}/push", {"branch": "refs/heads/wtbranch", "expectSha": wt})
        assert code == 409 and body["error"] == QUEUE_BUSY and remote_sha(s, "refs/heads/wtbranch") == ""
        code, r = api_post(f"{SW}/push", {"branch": "refs/heads/wtbranch", "expectSha": sha_of(s, "HEAD", swt)})
        assert code == 200 and r["ok"] is True and remote_sha(s, "refs/heads/wtbranch") == wt   # 상관없는 폴더는 된다
    finally:
        held.close()
    code, r = api_post(f"{R}/push", {"branch": "refs/heads/main", "expectSha": sha})
    assert code == 200 and r["ok"] is True and remote_sha(s, "refs/heads/main") == sha


def test_page_relay_line_and_write_not_blocked(page_scene, monkeypatch):
    import config
    import settings_page
    import ui
    s = page_scene
    assert "data-relay" not in gbpage.render_page({}, "TOK")
    monkeypatch.setattr(config, "request_is_relay", lambda: True)
    html = gbpage.render_page({}, "TOK")
    assert f'id="gb-root" class="gb-app" data-relay="{ui.esc(settings_page.RELAY_RISK)}"' in html
    sha = commit_file(s.env, s.work, "p.txt", "relay push")
    code, r = api_post(f"{R}/push", {"branch": "refs/heads/main", "expectSha": sha})
    assert code == 200 and r["ok"] is True and remote_sha(s, "refs/heads/main") == sha


def test_get_on_write_path_404(page_scene):
    for act in ("fetch", "push", "merge", "pull", "update-selected"):
        code, body = api_get(f"{R}/{act}")
        assert (code, body) == (404, {"error": "없는 주소"}), act
    assert api_get(f"{R}/push-preview/x", branch="refs/heads/main")[0] == 404


def test_favorite_roundtrip_on_off(page_scene):
    import gbstore
    s = page_scene
    assert api_get(f"{R}/favorites") == (200, {"favorites": []})
    code, r = api_post(f"{R}/favorite", {"ref": "refs/heads/feature", "on": "1"})
    assert (code, r) == (200, {"favorites": ["refs/heads/feature"]})
    code, r = api_post(f"{W}/favorite", {"ref": "refs/remotes/origin/side", "on": "1"})
    assert code == 200
    assert api_get(f"{R}/favorites") == (200, {"favorites": ["refs/heads/feature"]})        # 저장소별
    assert api_get(f"{W}/favorites") == (200, {"favorites": ["refs/remotes/origin/side"]})
    assert gbstore.favorites("r:edge") == ["refs/heads/feature"]
    code, r = api_post(f"{R}/favorite", {"ref": "refs/heads/feature", "on": "0"})
    assert (code, r) == (200, {"favorites": []})
    assert sha_of(s, "feature")                                                            # git 은 건드리지 않았다


def test_favorite_missing_ref_refused_but_deleted_ref_can_turn_off(page_scene):
    import gbstore
    code, r = api_post(f"{R}/favorite", {"ref": "refs/heads/nope", "on": "1"})
    assert code == 400 and "찾을 수 없음" in r["error"]
    assert gbstore.favorites("r:edge") == []
    gbstore.set_favorite("r:edge", "refs/heads/gone", True)                                # 지금은 없는 ref
    code, r = api_post(f"{R}/favorite", {"ref": "refs/heads/gone", "on": "0"})
    assert (code, r) == (200, {"favorites": []})


def test_favorite_short_name_and_bad_input_400(page_scene):
    for form in ({"ref": "main", "on": "1"}, {"ref": "main", "on": "0"}, {"ref": "refs/heads/main"},
                 {"ref": "refs/heads/main", "on": "yes"}, {"on": "1"}, {"ref": "refs/heads/a..b", "on": "0"}):
        code, r = api_post(f"{R}/favorite", form)
        assert code == 400 and r["error"], form
    assert api_get(f"{R}/favorites") == (200, {"favorites": []})
    assert api_post("/gitbench/api/r:none/favorite", {"ref": "refs/heads/main", "on": "1"})[0] == 404
    assert api_get("/gitbench/api/r:none/favorites")[0] == 404


def test_favorite_is_write_route_and_no_repo_lock(page_scene):
    spec = importlib.util.spec_from_file_location("wdplugin_gitbench_fav", os.path.join(_PLUGIN, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    assert plugin._is_write("/gitbench/api/w:x/favorite")
    assert not plugin._is_write("/gitbench/api/w:x/favorites")          # GET 쪽 이름은 쓰기가 아니다
    held = gblock.writing(gbrepos.find("r:edge", *gbrepos.configured()))
    with held:                                                          # 저장소 잠금을 쥐고 있어도 즐겨찾기는 된다
        code, _ = api_post(f"{R}/favorite", {"ref": "refs/heads/main", "on": "1"})
    assert code == 200


# ── 판 3 Task 5 — 즐겨찾기 별·폴더로 묶기·즐겨찾기만 보기·보기 메뉴 닫힘(소스 글 단언; 동작은 Task 7 하네스가 잰다) ──
def test_js_view_menu_and_fav():
    src = _src(JS)
    assert "gb.view" in src and "msr--fill" in src
    assert "S.menu = null" in _fn(src, "openDlg")                    # 상자를 여는 공통 자리에서 보기 메뉴를 먼저 닫는다
    # 즐겨찾기 — 읽기·쓰기 주소와 폼 본문, 화면 값은 서버 응답으로만 바꾼다(낙관적 갱신 없음)
    assert "keyUrl() + '/favorites'" in _fn(src, "loadFavs")
    tg = _fn(src, "toggleFav")
    assert "keyUrl() + '/favorite'" in tg and "{ ref: id, on: on ? '1' : '0' }" in tg and "res.favorites" in tg
    assert "S.favs.add" not in src and "S.favs.delete" not in src
    assert "S.favs = new Set()" in _fn(src, "switchRepo") and "loadFavs()" in _fn(src, "switchRepo")
    # 트리 — 즐겨찾기 잎은 폴더 밖 맨 위, 끄면 폴더를 만들지 않고, 즐겨찾기만 보기는 거르기와 곱
    fo = _fn(src, "folder")
    assert "S.view.group ? l.disp.split('/') : [l.disp]" in fo and "fav: true" in fo
    vr = _fn(src, "visibleRows")
    assert "S.view.favOnly" in vr and "!!n.fav" in vr and "narrowed && !any(n.children)" in vr
    assert "icon('star', 'msr--fill star')" in _fn(src, "rowEl")
    tp = _fn(src, "treePane")
    assert "'data-act': 'favonly'" in tp and "'aria-pressed': String(S.view.favOnly)" in tp and "icon('tune')" in tp
    vm = _fn(src, "viewMenu")
    vc = src[src.index("const viewChecks"):src.index("// 보기 메뉴(판단 11")]          # 체크 칸 둘은 한 곳(데스크톱 메뉴·폰 시트가 같이 쓴다)
    assert "'폴더로 묶기(이름의 / 기준)'" in vc and "'즐겨찾기만 보기'" in vc and "'vgroup'" in vc and "'vfav'" in vc
    assert vm.index("viewChecks()") < vm.index("'selbehind'")                 # 체크 칸이 메뉴 맨 위
    # 넣고 빼기 — 데스크톱 s, 폰 행 시트(행 메뉴는 Task 6)
    assert "s: () =>" in _fn(src, "onKey") and "toggleFav(S.primary)" in _fn(src, "onKey")
    assert "'즐겨찾기 빼기'" in _fn(src, "rowModel") and "'data-act': 'fav'" in _fn(src, "rowModel")
    assert "case 'fav':" in _fn(src, "act")


def test_js_view_menu_closes_and_traps_tab():
    """Minor 8 — 열린 동안 창 resize·트리 칸 scroll 이면 닫고, Tab 은 메뉴 안에서 돈다(Shift+Tab 거꾸로), Esc 는 닫고 단추로."""
    src = _src(JS)
    assert "if (S.menu) { S.menu = null; render(); return; }" in src[src.index("window.addEventListener('resize'"):]
    sc = src[src.index("document.addEventListener('scroll'"):]
    sc = sc[:sc.index("}, true);")]
    assert "S.menu" in sc and "data-scroll') === 'tree'" in sc and "S.menu = null" in sc
    key = _fn(src, "onKey")
    assert "if (S.menu && menuKeys(ev)) return;" in key[:key.index("if (isPhone() || shellBusy()) return;")]   # 두 메뉴가 한 길
    menu = _fn(src, "menuKeys")
    tab = menu[menu.index("ev.key === 'Tab'"):]
    assert "ev.preventDefault()" in tab and "ev.shiftKey" in tab and "S.menu = null" not in tab
    assert "ev.key === 'Escape'" in menu and "'viewmenu'" in menu and "'t:' + S.menu.id" in menu


def test_js_fetch_unknown_outcome_also_rereads_log():
    """Minor 7 — 가져오기 결과를 모르는(0·5xx) 길도 원격 브랜치·비교 중이면 커밋 표를 다시 읽는다."""
    fetch = _fn(_src(JS), "doFetch")
    catch = fetch[fetch.index("} catch (e) {"):fetch.index("} finally {")]
    assert "if (kindOf(S.logRef) === 'remote' || S.cmp) loadLog();" in catch


# ── 판 3 Task 6 — 지우기·되살리기 화면·행 메뉴·10초 알림·폰 보기 시트(소스 글 단언; 동작은 Task 7 하네스가 잰다) ──
def test_js_row_menu_items_and_keys():
    src = _src(JS)
    rm = _fn(src, "rowMenu")
    for label in ("'커밋 보기'", "'즐겨찾기 빼기'", "'즐겨찾기 넣기'", "'push'", "'브랜치 지우기'", "'되살리기'"):
        assert label in rm, label
    assert "`선택 업데이트" not in rm and "'선택 업데이트('" in rm
    # 지우기 항목은 작업 폴더의 로컬만, 막힘은 꺼진 항목(aria-disabled, 초점은 간다) + 까닭 한 줄
    assert "isWork() && kindOf(id) === 'local'" in rm and "delBlock(id)" in rm and "'aria-disabled'" in rm and "'Delete'" in rm
    blk = _fn(src, "delBlock")
    assert "l.merged" in blk and "l.worktree" in blk and "curName()" in blk
    # 우클릭·Shift+F10·Delete — 데스크톱만, Delete 는 작업 폴더의 로컬 기준 행
    assert "addEventListener('contextmenu'" in src and "openRowMenu(id, ev.clientX, ev.clientY)" in src
    key = _fn(src, "onKey")
    assert "k === 'F10' && ev.shiftKey" in key and "openRowMenu(id, b.left + 24, b.bottom)" in key
    assert "k === 'Delete' && isWork()" in key and "openDel(tid)" in key
    dk = key[key.index("k === 'Delete' && isWork()"):]
    dk = dk[:dk.index("return;")]
    assert "row ? row.getAttribute('data-row') : S.primary" in dk and "kindOf(tid) === 'local'" in dk and "note(NO_DEL)" in dk   # 지운 브랜치 잎 위에서는 대상이 로컬이 아니라 까닭 줄
    # 메뉴를 열면 닫힘·Tab 규칙은 보기 메뉴와 같은 한 함수다
    assert src.count("function menuKeys(") == 1 and "S.menu.kind === 'row'" in _fn(src, "menuKeys")
    # 단축키 목록
    dm = _fn(src, "dlgModel")
    assert "k('Delete'," in dm and "k('Shift+F10'," in dm and "k('s'," in dm


def test_js_delete_preview_and_run():
    src = _src(JS)
    assert "keyUrl() + '/delete-preview?branch='" in _fn(src, "loadPreview")
    dm = _fn(src, "delModel")
    for word in ("'끝 커밋'", "'들어 있는 곳'", "'upstream'", "원격 브랜치는 그대로 둔다", "pv.reason", "cls: 'btn dangerb'", "'지우기'", "pv.canDelete"):
        assert word in dm, word
    rd = _fn(src, "runDel")
    assert "keyUrl() + '/delete-branch'" in rd and "{ branch: pv.branch, expectSha: pv.sha }" in rd
    assert "afterWrite(); loadDeleted();" in rd and "tidyDone('del'" in rd
    td = _fn(src, "tidyDone")
    assert "res && res.ok" in td and "' 지움', 'undo', '되살리기'" in td   # 성공이면 상자를 닫고 10초 알림
    assert "t: 'tidyres'" in td                                       # 409·git 거절·결과 모름은 결과 상자
    tm = _fn(src, "tidyResultModel")
    assert "refused(err.code, err.body)" in tm and "btn('repv', '다시 미리보기')" in tm and "res.output" in tm
    act = _fn(src, "act")
    assert "d.t === 'tidyres'" in act and "openDel(d.arg)" in act
    assert "S.dlg.t === 'del'" in _fn(src, "runWrite") and "runDel()" in _fn(src, "runWrite")
    assert "'--force'" not in src and "'-D'" not in src


def test_js_restore_preview_toast_and_deleted_group():
    src = _src(JS)
    assert "keyUrl() + '/restore-preview?name='" in _fn(src, "loadPreview")
    assert "keyUrl() + '/restore-branch'" in _fn(src, "postRestore") and "{ name, sha }" in _fn(src, "postRestore")
    rm = _fn(src, "restoreModel")
    assert "'sha'" in rm and "'지운 때'" in rm and "upstream 은 다시 잇지 않는다" in rm and "pv.canRestore" in rm
    assert "' 되살림 — ' + s8(res.sha)" in _fn(src, "tidyDone") and "tidyDone('restore'" in _fn(src, "runRestore")
    # 묶음 — 작업 폴더이고 기록이 있을 때만 트리 끝, 기본 접힘, 잎은 이름 · sha 8자 · 지운 때. 등록 저장소에서는 안 그린다
    assert "new Set(['g:tags', 'g:deleted'])" in src
    tg, dg = _fn(src, "treeGroups"), _fn(src, "deletedGroup")
    assert "!ownWork() || !S.deleted.length" in dg and "'지운 브랜치'" in dg and tg.index("'g:tags'") < tg.index("out.concat(deletedGroup())")
    re_ = _fn(src, "rowEl")
    assert "l.kind === 'deleted'" in re_ and "s8(l.info.sha)" in re_ and "fmtDate(l.info.at)" in re_ and "눌러 되살리기" in re_
    assert "isDel(id)" in src[src.index("root.addEventListener('click'"):] and "openRestoreRow(id)" in src
    # 알림 — role=status, 마우스·포커스가 올라 있으면 시간을 멈춘다(WCAG 2.2.1), 10초
    assert "role: 'status'" in src[src.index("const toastHost"):src.index("const toastHost") + 120]
    tt = _fn(src, "toast")
    assert "left: 10000" in tt
    hold = _fn(src, "holdToast")
    assert "t.hover || t.focus" in hold and "clearTimeout(timers.toast)" in hold
    for ev in ("'pointerenter'", "'pointerleave'", "'focusin'", "'focusout'"):
        assert "toastHost.addEventListener(" + ev in src, ev
    assert "S.toast = null; renderToast();" in _fn(src, "switchRepo")
    assert "loadDeleted()" in _fn(src, "switchRepo") and "loadDeleted()" in _fn(src, "reloadAll")


def test_js_phone_view_sheet_and_row_sheet_delete():
    src = _src(JS)
    mb = _fn(src, "mBranches")
    assert "'data-act': 'viewsheet'" in mb and "'aria-label': '보기 설정'" in mb and "}, icon('tune'))" in mb   # 아이콘만(이슈 #20278 어긋남 46)
    assert "'data-pact': 'viewsheet'" in mb and "'data-tip': '보기 설정'" in mb          # 폰 「이 화면」 칸 대신 누르기 · 길게 누르기 툴팁
    assert "case 'viewsheet': openDlg({ t: 'view' }" in _fn(src, "act")
    dm = _fn(src, "dlgModel")
    assert "d.t === 'view'" in dm and "viewChecks(true)" in dm
    vc = src[src.index("const viewChecks"):src.index("// 보기 메뉴(판단 11")]
    assert "'폴더로 묶기(이름의 / 기준)'" in vc and "'즐겨찾기만 보기'" in vc
    assert "viewChecks()" in _fn(src, "viewMenu")                    # 데스크톱 메뉴와 같은 단추
    # 시트 꼴 — Tab 으로 닿아야 하고(tabindex -1 없음) role=menu 밖이라 checkbox. 메뉴 꼴은 그대로 menuitemcheckbox
    vcf = _fn(src, "viewCheck")
    assert "role: sheet ? 'checkbox' : 'menuitemcheckbox'" in vcf and "tabindex: sheet ? null : '-1'" in vcf
    assert "viewChecks(true)" in dm and "viewChecks(true)" not in _fn(src, "viewMenu")
    rm = _fn(src, "rowModel")
    assert "'브랜치 지우기'" in rm and "isWork() && kindOf(id) === 'local'" in rm and "disabled: why" in rm
    # 지운 브랜치 잎은 길게 눌러도 시트가 없다
    assert "isDel(row.getAttribute('data-row'))" in src[src.index("let HOLD = null;"):]


def test_js_is_work_follows_shares_with():
    """I4 — 등록 저장소와 공통 폴더를 나누는 작업 폴더(목록 행 `sharesWith`)는 화면도 등록 저장소로 친다: 지우기 입구·
    Delete 키·「지운 브랜치」 묶음이 모두 `ownWork()` 를 거치므로 그 함수 하나가 `sharesWith` 를 본다."""
    src = _src(JS)
    assert "ownWork()" in _fn(src, "isWork") and "r.kind === 'w' && !r.sharesWith" in _fn(src, "ownWork")


def test_set_url_keeps_the_other_query_keys():
    """판 6 최종 리뷰(fix23 M-1) — 저장소를 바꿔 주소를 갈 때 `repo=` 만 갈고 다른 질의(사외 길 탭 범위 `wdscope=` 등)는 남긴다. 지우면 다시 실을 때
    탭 범위가 Referer 로만 남는다. 함수 원문을 gitbench.js 에서 떼어 node 로 잰다."""
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node 가 없다")
    src = open(os.path.join(_PLUGIN, "web", "gitbench.js"), encoding="utf-8").read()
    m = re.search(r"  function setUrl\(k\) \{\n.*?\n  \}\n", src, re.S)
    assert m, "gitbench.js 의 setUrl 꼴이 바뀌었다"
    js = "var SRC = " + json.dumps(m.group(0)) + r""";
    function run(search, k){
      var got = null, location = {search: search}, history = {state: {x: 1}, replaceState: function(s, t, u){ got = [s, u]; }};
      var setUrl = new Function('location', 'history', 'PAGE', 'S', 'URLSearchParams', SRC + '; return setUrl;')(location, history, '/b/gitbench', {stack: [1, 2]}, URLSearchParams);
      setUrl(k); return got;
    }
    console.log(JSON.stringify([run('?wdscope=edge', 'watchdog'), run('?repo=old&wdscope=all', 'new'), run('', 'a b'), run('?repo=x&wdscope=edge', null)]));
    """
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert [u for _s, u in got] == ["/b/gitbench?wdscope=edge&repo=watchdog", "/b/gitbench?repo=new&wdscope=all", "/b/gitbench?repo=a+b",
                                    "/b/gitbench?wdscope=edge"]
    assert got[0][0] == {"x": 1, "gb": 2}


def test_panes_columns_grow_with_the_window_but_keep_1280_as_it_was():
    """7-1(팀원 요청 #2513) — 브랜치 칸과 상세 칸은 창 폭을 따라 넓어진다. 아래 한계 둘이 1280 에서는 예전 256·352 와 같다
    (본문 칼럼이 1280 창에서 ~1000px 안팎이라 16%·22% 가 한계 밑이다). 비교 보기(`.gb-diffmode`)도 브랜치 칸이 같다."""
    css = _src(CSS)
    tree, det = "clamp(256px,16%,420px)", "clamp(352px,22%,560px)"
    squeezed = css.replace(" ", "")
    assert f"grid-template-columns:{tree} minmax(0,1fr) {det}".replace(" ", "") in squeezed
    assert f".gb-panes.gb-diffmode{{grid-template-columns:{tree} minmax(0,1fr)}}".replace(" ", "") in squeezed
    # 1280 창의 본문 폭(레일 240 · 여백 28 둘 = 984)에서 두 값이 한계에 걸려 예전 값과 같다
    body = 1280 - 240 - 2 * 28
    assert min(max(256, body * 0.16), 420) == 256 and min(max(352, body * 0.22), 560) == 352
    # 2863 창(#2513 의 창)은 본문 칼럼 상한이 풀려 둘 다 넓어진다
    wide = 2863 - 252 - 2 * 32
    assert min(max(256, wide * 0.16), 420) > 256 and min(max(352, wide * 0.22), 560) > 352


def test_dirty_pill_uses_difference_not_edit_note():
    """이슈 #20279 판 2 어긋남 36 — 바뀐 파일 표지는 `difference`(`edit_note` 는 「적기」 몫)."""
    body = _fn(_src(JS), "dirtyPill")
    assert "icon('difference', 's16')" in body and "edit_note" not in body
