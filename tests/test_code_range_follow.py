"""트리·파일·diff 가 비교 범위를 잇는다(이슈 #1374 Task 9 — spec 5.4 끝 둘·5.13, 결정 15·36·50·85, C31·C33·C35,
대응표 27·32·33·34).

지키는 것. ① 원격 브랜치(개인 모드, 같은 이름 로컬 없음)의 트리·파일·diff 는 주소의 `from`·`to`·`mode`·`grp`·`lq` 를
칩·트리 줄·레일·앞·다음 링크로 잇고, 트리 표식과 파일 본문 칠은 그 범위로 센다. ② 파일·diff 위 띠는 들어온 목록 하나
(`grp`·`lq`) 안에서 「N개 중 K번째」와 앞·다음이고, 목록은 주소의 `to` 로 git 에서 다시 세운다 — 끝이 움직여도 같다.
큰 범위는 띠만 조각(`frag=band`)이다. ③ 원격 브랜치 파일 머리는 「편집↗」 자리에 「원격 보기 바꿔 이 파일 열기」이고,
원격 보기가 이 브랜치 이 끝이면 그 폴더의 code-server 주소다. 로컬 브랜치는 그대로다. ④ 트리 화면 `q` 는 레일 칸에
실리고 tree.js 가 로드 때 한 번 거른다. ⑤ 팀 모드는 이 칸을 읽지 않는다. 저장소는 임시 bare origin 과 복제본뿐이다.
"""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeseen  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import remotebranch  # noqa: E402
import remoteview  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

git = helpers.git
B = "origin/for-a"


@pytest.fixture
def rc(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, "edge", str(p.mine))
    monkeypatch.setattr(fetchstate, "kick", lambda key: None)
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    codeview._CHANGED_SET_CACHE.clear()
    return p


def _fetch(p):
    git(p.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()
    codeview._BRANCH_MAP_CACHE.clear()


def _push(p, files, msg="고침", branch="for-a", **kw):
    sha = helpers.mate_push(p, branch, files, msg, **kw)
    _fetch(p)
    return sha


def _get(action, sub="", q=None, ref=B):
    r = codeview.handle(codeview.url("edge", ref, action, sub), {k: [v] for k, v in (q or {}).items() if v})
    assert r.code == 200, (r.code, str(r.body)[:400])
    return r.body


def _base_range(p, to):
    mb = git(p.mine, "merge-base", "origin/develop", to)
    return {"from": mb, "to": to, "mode": "base"}


def _text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s)))


def _chips(body):
    m = re.search(r'<div class="chips">((?:(?!</div>).)*?>변경</a>.*?)</div>', body, re.S)   # 쉘 탭 칩 줄 말고 화면 칩
    assert m, "칩 줄이 없다"
    return {re.sub(r"<[^>]+>", "", a).strip(): (h, "chip on" in cls)
            for cls, h, a in re.findall(r'<a class="(chip[^"]*)" href="([^"]*)">(.*?)</a>', m.group(1))}


def _qs(href):
    return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(html.unescape(href)).query).items()}


def _band(body):
    m = re.search(r'<div class="fileband"[^>]*>(.*?)</div>', body, re.S)
    assert m, "띠가 없다"
    return m.group(1)


def _navlink(band, label):
    """앞·다음 — (주소 또는 None(꺼짐), title)."""
    m = re.search(r'<(a|span) class="btn sm ghost"([^>]*)>' + label + "</", band)
    assert m, label
    attrs = m.group(2)
    href = re.search(r'href="([^"]*)"', attrs)
    title = re.search(r'title="([^"]*)"', attrs)
    return (html.unescape(href.group(1)) if href else None), (html.unescape(title.group(1)) if title else "")


# ── 칩·트리가 범위를 잇는다(결정 36) ─────────────────────────────────────────

def test_tree_blob_diff_keep_from_to_mode_in_chips(rc):
    a1 = _push(rc, {"src/a.txt": "1\n", "lib/b.txt": "1\n"})
    rng = _base_range(rc, a1)
    for action, sub, q in (("blob", "src/a.txt", dict(rng, grp="")),
                           ("diff", "src/a.txt", dict(rng, a=rng["from"], b=a1)),
                           ("tree", "", rng)):
        body = _get(action, sub, q)
        chips = _chips(body)
        ch, ch_on = chips["변경"]
        tr, tr_on = chips["트리"]
        assert _qs(ch) == {"from": rng["from"], "to": a1, "mode": "base"}, action
        assert {k: v for k, v in _qs(tr).items() if k in ("from", "to", "mode")} == rng, action
        assert ch_on == (action != "tree") and tr_on == (action == "tree"), action
        assert "from=" not in chips["검색"][0]
    # 트리 화면 — 줄·레일 링크가 범위를 싣고, 표식은 범위로 센다
    body = _get("tree", "", rng)
    assert re.search(r'<a class="row" href="[^"]*/tree/src\?[^"]*from=' + rng["from"], body)
    assert re.search(r'class="tdir[^"]*" data-dir="src" href="[^"]*from=' + rng["from"], body)
    assert re.search(r'data-tree="[^"]*/tree/src\?[^"]*from=' + rng["from"], body)
    assert 'src/ <span class="badge">변경 1</span>' in body
    assert "develop 에서 갈라진 뒤" in _text(body) and "바뀐 파일 2개" in _text(body)
    # 레일 폴더 조각도 범위로 센다(범위 밖 a1 뒤 커밋은 표식에 안 든다)
    _push(rc, {"src/z.txt": "1\n"})
    r = codeview.handle(codeview.url("edge", B, "tree", "src"), {"frag": ["1"], **{k: [v] for k, v in rng.items()}})
    assert r.code == 200 and "z.txt" in r.body and "z.txt <span" not in r.body
    assert re.search(r'a\.txt <span class="pill', r.body)


def test_changes_screen_tree_chip_carries_range(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    body = _get("changes")
    tr, _on = _chips(body)["트리"]
    q = _qs(tr)
    assert q["to"] == a1 and q["mode"] == "base" and len(q["from"]) == 40


# ── 앞·다음 띠(결정 85) ──────────────────────────────────────────────────────

def test_band_k_of_n_and_prev_next_within_group_and_filter(rc):
    a1 = _push(rc, {"src/a.txt": "1\n", "src/b.txt": "1\n", "src/c.txt": "1\n", "lib/d.txt": "1\n"})
    rng = dict(_base_range(rc, a1), grp="")
    body = _get("blob", "src/b.txt", rng)
    band = _band(body)
    assert "develop 에서 갈라진 뒤 · 바뀐 파일 4개 중 3번째" in _text(band)       # lib/ 가 앞 — 변경 목록 순서
    prev, ptip = _navlink(band, "앞 파일")
    nxt, ntip = _navlink(band, "다음 파일")
    assert "/blob/src/a.txt?" in prev and ptip == "src/a.txt"
    assert "/blob/src/c.txt?" in nxt and ntip == "src/c.txt"
    assert _qs(nxt)["from"] == rng["from"] and _qs(nxt)["to"] == a1 and _qs(nxt)["mode"] == "base"
    first = _band(_get("blob", "lib/d.txt", rng))
    assert _navlink(first, "앞 파일") == (None, "첫 파일이다")
    last = _band(_get("blob", "src/c.txt", rng))
    assert _navlink(last, "다음 파일") == (None, "마지막 파일이다")
    # 거른 말 lq — 걸린 것만 센다
    band = _band(_get("blob", "src/b.txt", dict(rng, lq="SRC")))
    assert "「SRC」 로 거른 3개 중 2번째" in _text(band)
    nxt, _t = _navlink(band, "다음 파일")
    assert _qs(nxt)["lq"] == "SRC"
    # diff 화면 — 같은 띠에 「— 바뀐 줄」, 앞·다음은 diff 끼리
    body = _get("diff", "src/b.txt", dict(rng, a=rng["from"], b=a1))
    band = _band(body)
    assert "4개 중 3번째 — 바뀐 줄" in _text(band)
    nxt, _t = _navlink(band, "다음 파일")
    assert "/diff/src/c.txt?" in nxt and _qs(nxt)["a"] == rng["from"] and _qs(nxt)["b"] == a1
    # 목록 밖 파일 — 다음은 첫 파일
    band = _band(_get("blob", "README", rng))
    assert "이 파일은 그 목록에 없다" in _text(band)
    assert "/blob/lib/d.txt?" in _navlink(band, "다음 파일")[0]


def test_band_lists_only_and_dev_groups_separately(rc):
    _push(rc, {"src/a.txt": "1\n"})
    codeview.handle(codeview.url("edge", B, "changes"), {})            # 본 기록
    seen = git(rc.mine, "rev-parse", B)
    git(rc.mate, "checkout", "-q", "-B", "develop", "origin/develop", author="팀원")
    (rc.mate / "dev2.txt").write_text("d\n")
    git(rc.mate, "add", "dev2.txt", author="팀원")
    git(rc.mate, "commit", "-q", "-m", "develop 일", author="팀원")
    git(rc.mate, "push", "-q", "origin", "develop:develop", author="팀원")
    a2 = _push(rc, {"src/own.txt": "1\n", "src/own2.txt": "1\n"}, "내 일")
    git(rc.mate, "merge", "-q", "--no-ff", "-m", "develop 머지", "develop", author="팀원")
    git(rc.mate, "push", "-q", "origin", "for-a:for-a", author="팀원")
    _fetch(rc)
    tip = git(rc.mine, "rev-parse", B)
    assert a2 != tip
    rng = {"from": seen, "to": tip, "mode": "since"}
    band = _text(_band(_get("blob", "src/own2.txt", dict(rng, grp="only"))))
    assert "본 뒤 올라온 것 · 이 브랜치에만 있는 커밋이 바꾼 파일 2개 중 2번째" in band
    band = _band(_get("blob", "dev2.txt", dict(rng, grp="dev")))
    assert "develop 에도 있는 커밋이 바꾼 파일 1개 중 1번째" in _text(band)
    assert _navlink(band, "앞 파일")[0] is None and _navlink(band, "다음 파일")[0] is None


def test_band_uses_to_even_after_tip_moves(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    rng = dict(_base_range(rc, a1), grp="")
    _push(rc, {"src/b.txt": "1\n"})                                     # 끝이 움직였다
    body = _get("blob", "src/a.txt", rng)
    assert "바뀐 파일 1개 중 1번째" in _text(_band(body))
    assert "칠하지 않았다" in _text(body)                                 # 본문은 지금 끝 — 범위로 칠하지 않는다


def test_large_range_band_is_a_fragment(rc, monkeypatch):
    a1 = _push(rc, {"src/a.txt": "1\n", "src/b.txt": "1\n"})
    rng = dict(_base_range(rc, a1), grp="")
    monkeypatch.setattr(codeview, "BAND_INLINE_COMMITS", 0)
    body = _get("blob", "src/a.txt", rng)
    m = re.search(r'<div class="fileband"[^>]*data-band="([^"]*)"', body)
    assert m and "frag=band" in m.group(1) and "번째" not in _band(body)
    assert "<script>" in body[body.index("data-band="):]
    u = urllib.parse.urlsplit(html.unescape(m.group(1)))
    r = codeview.handle(u.path, urllib.parse.parse_qs(u.query))
    assert r.code == 200 and r.body.startswith('<div class="fileband"') and "2개 중 1번째" in r.body
    assert "<html" not in r.body
    u2 = html.unescape(m.group(1)).replace("/blob/", "/diff/")
    u2 = urllib.parse.urlsplit(u2)
    r = codeview.handle(u2.path, urllib.parse.parse_qs(u2.query))
    assert r.code == 200 and "— 바뀐 줄" in r.body
    # 범위가 틀리면 조각도 띠 없이 빈 조각
    r = codeview.handle(u.path, {"frag": ["band"], "from": ["x"], "to": [a1], "mode": ["base"]})
    assert r.code == 200 and "번째" not in r.body


def test_file_body_paints_changed_lines_in_range(rc):
    _push(rc, {"src/a.txt": "1\n2\n3\n4\n5\n"})
    seen = git(rc.mine, "rev-parse", B)
    a2 = _push(rc, {"src/a.txt": "1\n2\nTHREE\n4\n5\n6\n"})
    body = _get("blob", "src/a.txt", {"from": seen, "to": a2, "mode": "since", "grp": "only"})
    assert re.search(r'<div class="l wmod" id="L3">', body)
    assert re.search(r'<div class="l wadd" id="L6">', body)
    assert not re.search(r'<div class="l w\w+" id="L1">', body)
    t = _text(body)
    assert "에서 바뀜 +2 −1" in t and "바뀐 줄 보기" in t
    m = re.search(r'<a [^>]*href="([^"]*)"[^>]*>(?:(?!</a>).)*?바뀐 줄 보기', body, re.S)
    assert m and "/diff/src/a.txt?" in m.group(1) and _qs(m.group(1))["a"] == seen and _qs(m.group(1))["b"] == a2


# ── 파일 머리의 원격 보기 단추(결정 15, 대응표 32, C31) ───────────────────────

def _form_fields(body, action):
    m = re.search(r'<form method="post" action="[^"]*' + re.escape(action) + r'"([^>]*)>(.*?)</form>', body, re.S)
    assert m, f"{action} 폼이 없다"
    f = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', m.group(2))}
    return f, m.group(1), m.group(2)


def test_file_head_offers_remote_view_switch_with_path(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    for action, q in (("blob", None), ("log", None), ("blob", dict(_base_range(rc, a1), grp=""))):
        body = _get(action, "src/a.txt", q)
        f, attrs, inner = _form_fields(body, "/o/remote-view/edge/switch")
        assert f["branch"] == B and f["seen"] == a1 and f["path"] == "src/a.txt", action
        assert f["back"].startswith(f"/code/edge/origin%2Ffor-a/{action}/src/a.txt"), f["back"]
        assert 'target="_blank"' in attrs and "원격 보기 바꿔 이 파일 열기" in inner and "open_in_new" in inner
        assert "편집↗" not in body
    if q:
        assert _qs(f["back"])["from"] == q["from"]


def test_file_head_code_server_link_when_view_is_this_sha(rc, monkeypatch):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    monkeypatch.setattr(remoteview, "load", lambda key: {"cur": {"branch": B, "sha": a1}})
    monkeypatch.setattr(remoteview, "head", lambda key: a1)
    body = _get("blob", "src/a.txt")
    assert "/o/remote-view/edge/switch" not in body
    m = re.search(r'<a [^>]*href="([^"]*)"[^>]*>(?:(?!</a>).)*?code-server 에서 열기</a>', body, re.S)
    assert m, "code-server 링크가 없다"
    u = urllib.parse.urlsplit(html.unescape(m.group(1)))
    q = urllib.parse.parse_qs(u.query)
    where = remoteview.path_for("edge")
    assert q["folder"] == [where]
    assert json.loads(q["payload"][0])[1][1].endswith(where + "/src/a.txt")
    # HEAD 가 cur 와 다르면(셸에서 옮겼다) 바꾸기 단추로
    monkeypatch.setattr(remoteview, "head", lambda key: "f" * 40)
    assert "/o/remote-view/edge/switch" in _get("blob", "src/a.txt")


def test_local_branch_keeps_edit_link(rc):
    body = _get("blob", "README", ref="develop")
    assert "편집↗" in body and "/o/remote-view/" not in body
    assert 'class="fileband"' not in _get("blob", "README", {"from": "a" * 40, "to": "b" * 40, "mode": "base"},
                                          ref="develop")


# ── 트리 q(C33, 대응표 33) ───────────────────────────────────────────────────

def test_tree_q_prefills_rail_find(rc):
    _push(rc, {"src/a.txt": "1\n"})
    body = _get("tree", "", {"q": "a.txt"})
    assert re.search(r'<input class="treefind" type="search" value="a\.txt"', body)
    assert not re.search(r'<input class="treefind" [^>]*value=', _get("tree"))
    # 파일 화면의 q(검색에서 온 말)는 레일 칸에 싣지 않는다
    assert not re.search(r'<input class="treefind" [^>]*value=', _get("blob", "src/a.txt", {"q": "a"}))


def test_tree_js_runs_find_once_on_load_with_value():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    js = r"""
var calls=[];
function el(props){var o={classList:{contains:function(){return false;},add:function(){},remove:function(){},
  toggle:function(){}},getAttribute:function(k){return (o.attrs||{})[k]||null;},querySelector:function(){return null;},
  querySelectorAll:function(){return [];}};for(var k in props)o[k]=props[k];return o;}
function make(v){
  var head=el({attrs:{href:'/code/edge/x/tree'}}), body=el({innerHTML:'<b>처음</b>'});
  var rail=el({querySelector:function(s){return s==='.railbody'?body:s==='.railhead a'?head:null;}});
  var inp=el({value:v,closest:function(){return rail;}});
  return {inp:inp,rail:rail};
}
function run(v){
  calls=[];var t=make(v);
  global.window={};global.location={href:'http://h/code/edge/x/tree?q=a',pathname:'/code/edge/x/tree'};
  global.document={querySelector:function(s){return s==='.coderail .treefind'?t.inp:null;},
    querySelectorAll:function(){return [];},addEventListener:function(){},documentElement:{style:{}}};
  global.fetch=function(u){calls.push(u);return {then:function(){return {then:function(){return {catch:function(){}};}};}};};
  global.URL=require('url').URL;global.history={replaceState:function(){}};
  global.setTimeout=function(){throw new Error('timer');};
  eval(SRC);
  return calls.slice();
}
var SRC=require('fs').readFileSync(process.argv[1],'utf8');
console.log(JSON.stringify({withv:run('a.txt'),empty:run('')}));
"""
    p = subprocess.run([node, "-e", js, os.path.join(os.path.dirname(codeview.__file__), "web", "tree.js")],
                       capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    o = json.loads(p.stdout.strip().splitlines()[-1])
    assert len(o["withv"]) == 1 and "frag=1" in o["withv"][0] and "q=a.txt" in o["withv"][0]
    assert o["empty"] == []


# ── 팀 모드(5.13) ───────────────────────────────────────────────────────────

def test_team_mode_ignores_range_params(rc, monkeypatch):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    rng = dict(_base_range(rc, a1), grp="")
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    for action, sub in (("blob", "src/a.txt"), ("tree", ""), ("diff", "src/a.txt")):
        body = _get(action, sub, rng)
        for part in ('class="fileband"', "data-band", "/o/remote-view/", "원격 보기 바꿔"):
            assert part not in body, (action, part)
        if action == "tree":
            assert "from=" not in _chips(body)["트리"][0]
    r = codeview.handle(codeview.url("edge", B, "blob", "src/a.txt"), {"frag": ["band"], **{k: [v] for k, v in rng.items()}})
    assert "번째" not in str(r.body)


def test_range_links_are_shas_not_names(rc):
    """C32·C35 — 범위 링크의 diff a·b 는 늘 sha 다(괄호 든 이름이 그 자리에 오지 않는다)."""
    a1 = _push(rc, {"src/a.txt": "1\n", "src/b.txt": "1\n"})
    rng = dict(_base_range(rc, a1), grp="")
    band = _band(_get("diff", "src/a.txt", dict(rng, a=rng["from"], b=a1)))
    nxt, _t = _navlink(band, "다음 파일")
    assert re.fullmatch(r"[0-9a-f]{40}", _qs(nxt)["a"]) and re.fullmatch(r"[0-9a-f]{40}", _qs(nxt)["b"])
    assert codeseen and tracker and ui
