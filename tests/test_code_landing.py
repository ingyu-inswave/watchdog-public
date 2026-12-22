"""/code 랜딩 — 찾기 칸 하나·묶음 순서·파일 찾기(이슈 #1374 Task 7 — spec 5.5·5.13, 결정 16·20·23·24·25·26·27·44·46·
57·58·59·60·78·82·83, Review Focus 1, 「어긋남」 1).

지키는 것. ① 카드 위 칸 하나(`name=ref`·숨은 `go=1`·`pick`)가 두 저장소를 거르고, Enter·「열기」의 저장소는 서버가
정확한 이름 → `pick` → sha 모양 → 친 글자 그대로 EdgeSquare 순으로 정한다. ② 카드 안은 기준 → 팀원 → 내 워크트리 →
다른 브랜치 → 최근 연 스냅샷이고 펼친 줄 수·접이·상한이 결정 46·83 대로다. ③ 파일 찾기 조각은 최근 연 파일 → 이름
같음 → 시작 → 듦 → 경로에만 순이고 머리 `X-Total` 이 걸린 수다. ④ 팀 모드는 칸만 서고 파일·받기·팀원은 없다.
⑤ 두 카드에 걸친 위·아래와 `pick` 이 node 위에서 실제로 돈다. 저장소는 임시 bare origin 과 복제본뿐이다(결정 86).
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codecache  # noqa: E402
import codepick  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import fetchstate  # noqa: E402
import gitlog  # noqa: E402
import helpers  # noqa: E402
import merge_queue  # noqa: E402
import remotebranch  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

git = helpers.git


class _Land:
    def __init__(self, e, c):
        self.e, self.c = e, c          # helpers.RemotePair — EdgeSquare 자리·claude-home 자리
        self.shas = {}


@pytest.fixture
def land(tmp_path, monkeypatch):
    """EdgeSquare 자리(`edge`, base develop) — 워크트리 i13-feat, 팀원 브랜치 for-meritz·`feature/x(y)`, 다른 로컬
    old-x. claude-home 자리(`claude`, base main) — 워크트리 worktree-i1055-console-ux."""
    (tmp_path / "e").mkdir()
    (tmp_path / "c").mkdir()
    e = helpers.remote_pair(tmp_path / "e")
    c = helpers.remote_pair(tmp_path / "c", base="main")
    helpers.use_repo(monkeypatch, "edge", str(e.mine))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(c.mine))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "base", "main")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(e.mine), str(c.mine)))
    monkeypatch.setattr(fetchstate, "kick", lambda key: None)
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    L = _Land(e, c)
    (c.mine / "c.txt").write_text("claude-home\n")                      # 두 자리의 첫 커밋 sha 가 같지 않게
    git(c.mine, "add", "c.txt")
    git(c.mine, "commit", "-q", "-m", "claude 쪽 커밋")
    git(e.mine, "worktree", "add", "-q", "-b", "i13-feat", str(e.mine / ".worktrees" / "i13-feat"))
    git(e.mine, "branch", "old-x")
    git(c.mine, "worktree", "add", "-q", "-b", "worktree-i1055-console-ux",
        str(c.mine / ".worktrees" / "i1055-console-ux"))
    for b, f, msg in (("for-meritz", "m.txt", "메리츠 화면 고침"), ("feature/x(y)", "x.txt", "괄호 든 이름")):
        L.shas[b] = helpers.mate_push(e, b, {f: "1\n"}, msg)
    git(e.mine, "fetch", "-q", "origin")
    codeview._BRANCH_MAP_CACHE.clear()
    remotebranch.invalidate()
    return L


def _body(q=None):
    r = codeview.handle("/code", q or {})
    assert r.code == 200, r.body[:300]
    return r.body


def _markup(html):
    return re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", html, flags=re.S)


def _card(html, key):
    html = _markup(html)
    i = html.index(f'data-lcard="{key}"')
    j = html.find("data-lcard=", i + 1)
    return html[i:j if j > 0 else len(html)]


def _grp(html, gid):
    i = html.index(f'data-g="{gid}"')
    j = html.find('class="pkgrp"', i + 1)
    return html[i:j if j > 0 else len(html)]


def _loc(r):
    assert r.code == 302, (r.code, str(r.body)[:200])
    return dict(r.headers)["Location"]


# ── 칸·부제(결정 26·58) ─────────────────────────────────────────────────────

def test_landing_one_field_above_cards_name_ref_and_go(land):
    html = _markup(_body())
    forms = re.findall(r'<form method="get" action="/code"[^>]*>.*?</form>', html, re.S)
    assert len(forms) == 1                                              # 카드마다 칸이 아니라 하나
    f = forms[0]
    tag = re.search(r'<input[^>]*name="ref"[^>]*>', f).group(0)
    assert 'type="search"' in tag and "data-wd-find" in tag and "data-wd-filter" in tag and 'value=""' in tag
    assert f'data-delay="{remotebranch.FIND_DELAY_MS}"' in tag
    assert '<input type="hidden" name="go" value="1">' in f and 'name="pick" value=""' in f and "data-lpick" in f
    # 공용 거르기 칸(이슈 #20007 판 3 결정 이력 6) — 「찾기」 레이블·「열기」 단추가 없고 단추는 칸 안 지우기 하나
    assert 'name="repo"' not in f and "<label" not in f and "열기</button>" not in f
    assert f.count("<button") == 1 and "data-wd-fclear" in f and 'placeholder="브랜치·파일·커밋 필터"' in tag
    assert html.count('name="ref"') == 1
    assert html.index("data-lform") < html.index('data-lcard="edge"') < html.index('data-lcard="claude"')
    assert "브랜치·파일 이름 일부를 치면 두 저장소에서 바로 필터가 걸린다" in html
    assert '<div class="cardgrid wide" id="lgrid"' in html                    # 카드 격자 그대로(대응표 17)


def test_landing_wording_follows_repo_count(land, monkeypatch):
    """라이브 측정 — 저장소가 하나만 등록돼도 「두 저장소」·「두 카드」라고 말하지 않는다(부제·칸 안내·빈 상태·키 안내)."""
    monkeypatch.delitem(config.MERGE_REPOS, "claude")
    html = _markup(_body())
    assert html.count("data-lcard=") == 1
    for gone in ("두 저장소", "두 카드"):
        assert gone not in html, gone
    assert "브랜치·파일 이름 일부를 치면 저장소에서 바로 필터가 걸린다" in html
    assert 'data-wd-fzero data-subj="브랜치가"' in html                 # 0건 줄은 공용 줄(이슈 #20007 판 3)
    assert "위·아래 화살표 줄 고르기" in html


def test_landing_order_base_teammates_worktrees_other_recent(land):
    sha = git(land.e.mine, "rev-parse", "develop")
    codeview.get_snap("edge", sha)
    card = _card(_body(), "edge")
    marks = ['data-g="base"', 'data-g="mates"', 'data-g="held"', 'data-g="other"', 'data-g="snaps"', "data-lfiles hidden"]
    pos = [card.index(m) for m in marks]
    assert pos == sorted(pos), list(zip(marks, pos))
    assert ">기준<" in card and ">팀원 브랜치<" in card and ">내 워크트리<" in card and ">다른 브랜치<" in card
    assert ">최근 연 스냅샷<" in card
    held = _grp(card, "held")
    assert "브랜치를 잡은 것만" in held and "detached" in held                     # 곁 글과 툴팁(결정 46 r5)
    assert 'data-ref="i13-feat"' in held and 'data-ref="develop"' not in held    # 기준은 따로 선다
    mates = _grp(card, "mates")
    assert 'data-ref="origin/for-meritz"' in mates and "원격 보기 바꿔 열기" in mates   # /o 와 같은 꼴(결정 57)
    assert 'target="_blank"' in mates and 'name="back" value="/code"' in mates
    assert "변경 보기" in mates and 'data-fetchpoll="/code/fetch-state?repo=edge&amp;screen=landing"' in card
    other = _grp(card, "other")
    assert 'data-ref="old-x"' in other and 'data-ref="origin/for-meritz"' not in other
    # claude-home 은 팀원이 없어 팀원 묶음이 없다
    assert 'data-g="mates"' not in _card(_body(), "claude")


def test_base_row_goes_to_tree_with_changes_side_link(land):
    base = _grp(_card(_body(), "edge"), "base")
    assert '<a class="row-main" href="/code/edge/develop/tree"' in base
    assert '<a class="pkside" href="/code/edge/develop/changes"' in base and ">변경 보기</a>" in base
    assert 'data-href="/code/edge/develop/tree"' in base


def test_open_rows_5_fold_and_other_60_when_typing(land):
    for i in range(30):
        git(land.e.mine, "branch", f"b{i:02d}")
    remotebranch.invalidate()
    other = _grp(_card(_body(), "edge"), "other")
    assert (f'data-open="{remotebranch.OPEN_ROWS}" data-find-open="{remotebranch.FIND_OPEN_ROWS}" '
            f'data-find-max="{remotebranch.FIND_OTHER_MAX}"') in other
    head = other[other.index("data-fhead>"):other.index("<details")]
    body = other[other.index("data-fbody>"):]
    assert head.count("data-ref=") == remotebranch.OPEN_ROWS
    shown_body = len(re.findall(r'data-ref="[^"]*" data-repo="edge" data-f="[^"]*"(?! data-more)', body))
    assert shown_body == remotebranch.FOLD_OTHER                                # 펼침 5 + 접이 15
    n_all = other.count("data-ref=")
    assert other.count(" data-more hidden") == n_all - remotebranch.OPEN_ROWS - remotebranch.FOLD_OTHER
    assert f'<span data-fmore>{remotebranch.FOLD_OTHER}</span>개 더' in other
    assert "data-fover hidden" in other and "더 좁혀라" in other and "data-fovern" in other


def test_codefind_caps_more_rows_and_find_max():
    """`data-more` 줄은 안 칠 때 숨고, 칠 때는 `data-find-max` 까지만 보이며 넘으면 `[data-fover]` 가 걸린 수를 말한다."""
    js = _DOM + ui.CODEFIND_JS + r"""
var root=new El(), g=new El({'data-fgrp':'local','data-open':'1','data-find-open':'2','data-find-max':'3'}),
    head=new El({'data-fhead':''}), fold=new El({'data-ffold':''}), body=new El({'data-fbody':''}),
    more=new El({'data-fmore':''}), over=new El({'data-fover':''}), overn=new El({'data-fovern':''});
root.appendChild(g);g.appendChild(head);g.appendChild(fold);fold.appendChild(more);fold.appendChild(body);
g.appendChild(over);over.appendChild(overn);
var rs=[];
for(var i=0;i<6;i++){var r=new El({'data-f':'b'+i});if(i>=2)r.attrs['data-more']='';rs.push(r);(i?body:head).appendChild(r);}
var w=window.WDFind.wire(root), out={};
out.idle=w.apply(''); out.idleHidden=rs.map(function(r){return r.hidden;}); out.idleOver=over.hidden;
out.hits=w.apply('b'); out.typed=rs.map(function(r){return r.hidden;}); out.over=over.hidden; out.n=overn.textContent;
out.head=head.kids.length; out.more=more.textContent;
console.log(JSON.stringify(out));
"""
    o = _node(js)
    assert o["idleHidden"] == [False, False, True, True, True, True] and o["idleOver"] is True
    assert o["hits"] == 6 and o["typed"] == [False, False, False, True, True, True]   # 걸린 수는 상한 앞
    assert o["over"] is False and o["n"] == "6" and o["head"] == 2 and o["more"] == "1"


# ── Enter·「열기」의 서버 판정(결정 23) ─────────────────────────────────────────

@pytest.mark.parametrize("ref,pick,expect", [
    ("develop", "", ("edge", "develop")),                                       # 정확한 이름 — EdgeSquare 먼저
    ("main", "", ("claude", "main")),                                           # EdgeSquare 에 없으면 claude-home
    ("develop", "claude:worktree-i1055-console-ux", ("edge", "develop")),       # 정확한 이름이 pick 을 이긴다
    ("1055", "claude:worktree-i1055-console-ux", ("claude", "worktree-i1055-console-ux")),   # pick
    ("meritz", "edge:origin/for-meritz", ("edge", "origin/for-meritz")),
    ("1055", "claude:nope", ("edge", "1055")),                                  # 목록에 없는 pick 은 버린다
    ("nope-x", "", ("edge", "nope-x")),                                         # 친 글자 그대로 EdgeSquare
])
def test_landing_enter_server_order(ref, pick, expect, land):
    assert codeview.landing_target(ref, pick, "1") == expect
    q = {"ref": [ref], "go": ["1"]}
    if pick:
        q["pick"] = [pick]
    r = codeview.handle("/code", q)
    if expect[1] == "nope-x":
        assert r.code == 302 and _loc(r) == "/code/edge/nope-x/changes"          # 그 화면이 못 찾음을 말한다
    else:
        assert _loc(r) == codeview.url(expect[0], expect[1], "changes")


def test_landing_enter_sha_goes_to_that_repo_changes(land):
    c_sha = git(land.c.mine, "rev-parse", "main")
    e_sha = git(land.e.mine, "rev-parse", "develop")
    assert codeview.landing_target(c_sha[:9], "", "1") == ("claude", c_sha)
    assert _loc(codeview.handle("/code", {"ref": [c_sha[:9]], "go": ["1"]})) == f"/code/claude/{c_sha}/changes"
    assert codeview.landing_target(e_sha[:7].upper(), "", "1") == ("edge", e_sha)


def test_landing_bad_literal_is_404_without_redirect(land):
    assert codeview.handle("/code", {"ref": ["a b;ls"], "go": ["1"]}).code == 404
    assert codeview.handle("/code", {"ref": ["-x"], "go": ["1"]}).code == 404


def test_empty_submit_goes_to_edge_develop(land):
    assert _loc(codeview.handle("/code", {"go": ["1"]})) == "/code/edge/develop/changes"
    assert _loc(codeview.handle("/code", {"go": ["1"], "pick": ["claude:main"]})) == "/code/edge/develop/changes"
    # 「EdgeSquare」 는 등록 순서 첫 저장소다 — 기본 키(`MERGE_REPO_DEFAULT`)가 아니다
    order = list(config.MERGE_REPOS)
    assert codeview.landing_target("", "", "1") == (order[0], config.MERGE_REPOS[order[0]]["base"])


def test_old_repo_param_still_redirects(land):
    assert _loc(codeview.handle("/code", {"repo": ["claude"]})) == "/code/claude/main/changes"
    assert _loc(codeview.handle("/code", {"repo": ["edge"], "ref": ["i13-feat"]})) == "/code/edge/i13-feat/changes"
    assert codeview.handle("/code", {"repo": ["nope"]}).code == 404


def test_landing_pick_with_slash_and_parens_redirects(land):
    """Review Focus 1 — `/` 와 괄호가 든 원격 이름이 data-ref → pick → 302 → 변경 화면 주소를 지나 같은 브랜치로 온다."""
    name = "origin/feature/x(y)"
    mates = _grp(_card(_body(), "edge"), "mates")
    assert f'data-ref="{name}"' in mates
    loc = _loc(codeview.handle("/code", {"ref": ["x(y"], "pick": [f"edge:{name}"], "go": ["1"]}))
    assert loc == "/code/edge/origin%2Ffeature%2Fx%28y%29/changes"
    assert codeview.parse(loc) == ("edge", name, "changes", "")
    assert _loc(codeview.handle("/code", {"ref": [name], "go": ["1"]})) == loc                 # 정확한 이름
    assert codeview.handle(loc, {}).code == 200


def test_landing_card_failure_note_kept(land, monkeypatch):
    real = remotebranch.all_refs

    def boom(spec):
        if spec["path"] == str(land.c.mine):
            raise gitlog.GitError("git 죽음")
        return real(spec)
    monkeypatch.setattr(remotebranch, "all_refs", boom)
    html = _body()
    assert "브랜치 목록 실패" in _card(html, "claude") and "git 죽음" in _card(html, "claude")
    assert "브랜치 목록 실패" not in _card(html, "edge") and 'data-ref="old-x"' in _card(html, "edge")
    assert "data-wd-find" in html


# ── 파일 찾기(결정 27·82) ──────────────────────────────────────────────────

def _files_repo(land):
    m = land.e.mine
    for p in ("src/application.yml", "config/application.yml", "src/application-dev.yml", "bin/application",
              "docs/my-application.yml.md", "application/readme.txt", "src/other.txt"):
        f = m / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x\n")
    git(m, "add", "-A")
    git(m, "commit", "-q", "-m", "파일들")
    conn = tracker.connect()
    try:
        conn.execute("INSERT INTO code_recent(repo, path, at) VALUES('edge','docs/my-application.yml.md',"
                     "'2026-10-30T09:00:00')")
        conn.execute("INSERT INTO code_recent(repo, path, at) VALUES('claude','src/application.yml',"
                     "'2026-10-30T10:00:00')")
        conn.commit()
    finally:
        conn.close()


def _paths(body):
    return re.findall(r'data-lfile data-path="([^"]+)"', body)


def test_files_fragment_order_and_total_header(land, monkeypatch):
    _files_repo(land)
    r = codeview.render_files({"repo": ["edge"], "q": ["application"]})
    assert r.code == 200 and r.ctype.startswith("text/html") and dict(r.headers)["X-Total"] == "6"
    assert _paths(r.body) == ["docs/my-application.yml.md",                      # 최근 연 파일(그 저장소 것만)
                              "bin/application",                                 # 이름이 같음
                              "src/application.yml", "config/application.yml", "src/application-dev.yml",   # 시작
                              "application/readme.txt"]                          # 경로에만 듦
    assert "최근 연 파일" in r.body and "파일 — develop 에서" in r.body
    assert 'href="/code/edge/develop/blob/bin/application"' in r.body
    assert "<mark>application</mark>" in r.body and 'class="lrepo"' in r.body
    assert "트리에서" not in r.body                                              # 8줄 안에 다 든다
    monkeypatch.setattr(remotebranch, "FILE_FIND_ROWS", 3)
    r = codeview.render_files({"repo": ["edge"], "q": ["application"]})
    assert len(_paths(r.body)) == 3 and dict(r.headers)["X-Total"] == "6"
    assert 'href="/code/edge/develop/tree?q=application"' in r.body and "트리에서 6개 모두 보기" in r.body
    # 띄어 쓴 말은 모두 경로에 들어야 한다
    r = codeview.render_files({"repo": ["edge"], "q": ["src yml"]})
    assert _paths(r.body) == ["src/application.yml", "src/application-dev.yml"]
    with LiveConsole() as c:
        code, h, body = c.request("GET", "/code/files?repo=edge&q=application")
        assert code == 200 and h["x-total"] == "6" and h["content-type"].startswith("text/html")
        assert c.request("GET", "/code/files?repo=nope&q=application")[0] == 404


def test_files_fragment_min_two_chars_and_pending_line(land, monkeypatch):
    for q in ("a", " a ", ""):
        r = codeview.render_files({"repo": ["edge"], "q": [q]})
        assert r.code == 200 and r.body == "" and dict(r.headers)["X-Total"] == "0"
    monkeypatch.setattr(codecache, "snapshot", lambda key, sha: codecache.Pending(since=0))
    r = codeview.render_files({"repo": ["edge"], "q": ["application"]})
    assert "파일 목록 준비 중" in r.body and dict(r.headers)["X-Total"] == "0"
    assert dict(r.headers)["X-Pending"] == "1"
    assert codeview.render_files({"repo": ["nope"], "q": ["application"]}).code == 404


def test_landing_fragment_group_html(land):
    assert fetchstate.SCREENS["landing"] is codeview.landing_fragment
    frag = codeview.landing_fragment("edge", {})
    assert set(frag) == {"group_html"}
    assert 'data-g="mates"' in frag["group_html"] and 'data-ref="origin/for-meritz"' in frag["group_html"]
    assert codeview.landing_fragment("claude", {}) == {"group_html": ""}


def test_landing_empty_states_and_fetch_forms(land):
    html = _markup(_body({"q": ["hanacard"]}))
    top = html[html.index("data-lempty"):html.index('id="lgrid"')]
    # 첫 줄은 공용 0건 줄(이슈 #20007 판 3 결정 이력 6) — 글은 거르기 모듈이 친 글로 채운다, 받기 줄은 그 아래 그대로
    assert 'class="fbox-zero" data-wd-fzero data-subj="브랜치가" hidden' in top and "통합 검색에서 찾기</span></a>" in top
    assert top.index("data-wd-fzero") < top.index('class="stamp"') < top.index('action="/code/fetch"')
    text = re.sub(r"<[^>]+>", "", top)
    assert ("EdgeSquare 마지막 받기" in text or "EdgeSquare 받은 기록이 없다" in text) and "claude-home " in text
    # 카드 위 「가져오기」 하나는 두 저장소를 받는다(repo 칸이 비었다)
    form = re.search(r'<form method="post" action="/code/fetch"[^>]*>.*?</form>', top, re.S).group(0)
    assert 'name="repo" value=""' in form and 'name="back" value="/code"' in form and "data-lback" in form
    card = _card(html, "claude")
    assert "이 저장소에는 걸린 것이 없다" in card and "data-lnone hidden" in card and "개 걸림" in card
    assert 'value="hanacard"' in html                                         # 친 값을 칸에 되살린다(결정 78)


# ── 팀 모드(5.13) ─────────────────────────────────────────────────────────

# ── 키·JS(「어긋남」 1, 결정 20·16) ─────────────────────────────────────────

def test_keys_js_focus_search_finds_landing_field():
    js = ui.KEYS_JS
    i = js.index("function focusSearch(){")
    assert "document.querySelectorAll('input[name=q],input[data-wd-find]')" in js[i:i + 200]


def test_landing_and_o_embed_the_same_codefind_js(land):
    assert ui.CODEFIND_JS in _body()
    assert ui.CODEFIND_JS in codepick.render()
    assert _body().count(ui.CODEFIND_JS) == 1


def test_landing_get_kicks_fetch_without_blocking(land, monkeypatch):
    kicks = []
    monkeypatch.setattr(fetchstate, "kick", lambda key: kicks.append(key))

    def no_sync(*a, **k):
        raise AssertionError("랜딩 GET 이 받기를 기다렸다")
    monkeypatch.setattr(merge_queue, "push_pending", no_sync)
    monkeypatch.setattr(fetchstate, "fetch_now", no_sync)
    with LiveConsole() as c:
        code, _h, body = c.request("GET", "/code")
        assert code == 200 and "data-wd-find" in body
        assert sorted(kicks) == sorted(config.MERGE_REPOS)
        kicks.clear()
        code, h, _b = c.request("GET", "/code?ref=develop&go=1")
        assert code == 302 and kicks == []                                     # 넘겨 보내는 GET 은 받지 않는다


# ── node: 두 카드 위·아래·pick(결정 59·60·23) ──────────────────────────────

def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — codefind.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


_DOM = r"""
function El(attrs,tag){this.attrs=attrs||{};this.tagName=tag||'DIV';this.hidden=false;this.kids=[];this.listeners={};
  this.textContent='';this.innerHTML='';this.value='';this.open=false;var me=this;
  this.classList={s:{},toggle:function(c,on){if(on)this.s[c]=1;else delete this.s[c];},contains:function(c){return !!this.s[c];}};}
El.prototype.getAttribute=function(k){return k in this.attrs?this.attrs[k]:null;};
El.prototype.setAttribute=function(k,v){this.attrs[k]=String(v);};
El.prototype.removeAttribute=function(k){delete this.attrs[k];};
El.prototype.hasAttribute=function(k){return k in this.attrs;};
El.prototype.appendChild=function(c){var p=c.parentNode;if(p)p.kids=p.kids.filter(function(x){return x!==c;});
  this.kids.push(c);c.parentNode=this;return c;};
El.prototype.addEventListener=function(t,f){(this.listeners[t]=this.listeners[t]||[]).push(f);};
El.prototype.walk=function(){var o=[];this.kids.forEach(function(k){o.push(k);o=o.concat(k.walk());});return o;};
function sel(el,s){
  var m=s.match(/^\[([\w-]+)\]$/);
  return el.walk().filter(function(x){return m&&x.hasAttribute(m[1]);});
}
El.prototype.querySelectorAll=function(s){return sel(this,s);};
El.prototype.querySelector=function(s){return sel(this,s)[0]||null;};
var RST=global.setTimeout;var window={};var timers=[],tms=[];setTimeout=function(f,ms){timers.push(f);tms.push(ms);return timers.length;};
clearTimeout=function(){};
/* 공용 거르기 모듈(web/filterbox.js)이 싣는 자리 — 문서 단위 듣개·[data-wd-fhide] 찾기. 쉬는 시간(150ms) 타이머는 tick() 이 돌린다 */
var document={addEventListener:function(){},querySelectorAll:function(){return [];},querySelector:function(){return null;}};
function tick(){var t=timers;timers=[];tms=[];t.forEach(function(f){f();});}
"""

def _js():
    """랜딩 칸은 공용 거르기 칸(이슈 #20007 판 3) — 모듈을 화면 엔진 앞에 싣는다(실제 쪽과 같은 차례)."""
    return ui.FILTERBOX_JS + ui.CODEFIND_JS


def test_landing_js_cross_card_updown_and_pick():
    js = _DOM + _js() + r"""
var hist=[];var location={href:'http://h/code',pathname:'/code',search:'',hash:''};
var history={state:null,replaceState:function(s,t,u){hist.push(u);}};
function grp(card,gid,rows){
  var g=new El({'data-fgrp':'local','data-open':'0','data-find-open':'0','data-g':gid}),h=new El({'data-fhead':''});
  card.body.appendChild(g);g.appendChild(h);
  return rows.map(function(x){var r=new El({'data-f':x[0],'data-ref':x[0],'data-repo':card.key,'href':'/code/'+card.key+'/'+x[0]+'/changes'},'A');
    h.appendChild(r);return r;});
}
function card(key){
  var c=new El({'data-lcard':key}),hit=new El({'data-lhit':''}),body=new El({'data-lbody':''}),none=new El({'data-lnone':''});
  c.appendChild(hit);c.appendChild(body);body.appendChild(none);none.appendChild(new El({'data-fq':''}));
  return {el:c,key:key,hit:hit,body:body,none:none};
}
var root=new El({'data-land':'','data-files-min':'2','data-files-delay':'150'}),
    form=new El({'data-lform':''},'FORM'),inp=new El({'data-wd-filter':'','data-wd-find':'','data-unit':'브랜치','data-delay':'0'},'INPUT'),
    pick=new El({'data-lpick':''},'INPUT'),top=new El({'data-lempty':''}),grid=new El({'data-lgrid':''});
root.appendChild(form);form.appendChild(inp);form.appendChild(pick);root.appendChild(top);root.appendChild(grid);
var E=card('edge'),C=card('claude');grid.appendChild(E.el);grid.appendChild(C.el);
var e1=grp(E,'base',[['develop']]), e2=grp(E,'other',[['for-1055x'],['old-x']]),
    c1=grp(C,'held',[['worktree-i1055-console-ux']]);
/* 칸 상자(ui.filter_box) — 모듈이 수 자리를 여기서 찾는다 */
var fbox=new El({'data-wd-fbox':''}),fcount=new El({'data-wd-fcount':''});fbox.appendChild(fcount);inp.parentElement=fbox;
var L=window.WDFind.landing(root),out={};
function type(v){inp.value=v;inp.listeners.input.forEach(function(f){f({target:inp});});}
function key(k,comp){var ev={key:k,isComposing:!!comp,pd:false,preventDefault:function(){this.pd=true;},stopPropagation:function(){}};
  inp.listeners.keydown.forEach(function(f){f(ev);});return ev;}
function submit(){var ev={pd:false,preventDefault:function(){this.pd=true;}};form.listeners.submit.forEach(function(f){f(ev);});return ev;}
type('1055');tick();
out.pick0=pick.value; out.on0=e2[0].classList.contains('on');
out.hits=[E.hit.textContent,C.hit.textContent]; out.hitHidden=E.hit.hidden; out.count=fcount.textContent;
key('ArrowDown'); out.pick1=pick.value; out.on1=c1[0].classList.contains('on');
key('ArrowDown'); out.pick2=pick.value;                                      // 끝에서 멈춘다
key('ArrowUp',true); out.compose=pick.value;                                 // 조합 중 키는 비킨다
var s=submit(); out.submitPd=s.pd; out.submitPick=pick.value;
out.typing=grid.hasAttribute('data-typing'); out.hist=hist[hist.length-1];
type('develop'); out.noneC=C.none.hidden; out.noneE=E.none.hidden; out.fq=C.none.kids[0].textContent;
type('zzz'); out.top=top.hidden; out.bodies=[E.body.hidden,C.body.hidden]; out.zero=E.hit.textContent; out.count0=fcount.textContent;
var esc=key('Escape'); tick(); out.cleared=inp.value; out.topAfter=top.hidden; out.typing2=grid.hasAttribute('data-typing');
out.pickIdle=pick.value; out.histIdle=hist[hist.length-1];
key('ArrowDown'); key('ArrowDown'); var s2=submit(); out.idlePd=s2.pd; out.idleHref=location.href;
console.log(JSON.stringify(out));
"""
    o = _node(js)
    assert o["pick0"] == "edge:for-1055x" and o["on0"] is True                 # 치면 맨 위(EdgeSquare 카드)가 골라진다
    assert o["hits"] == ["1개 걸림", "1개 걸림"] and o["hitHidden"] is False
    assert o["count"] == "브랜치 2건"                                          # 칸 안 수 = 두 카드의 걸린 줄 합(이슈 #20007 판 3)
    assert o["pick1"] == "claude:worktree-i1055-console-ux" and o["on1"] is True   # 카드를 넘는다(결정 60)
    assert o["pick2"] == "claude:worktree-i1055-console-ux"
    assert o["compose"] == "claude:worktree-i1055-console-ux"
    assert o["submitPd"] is False and o["submitPick"] == "claude:worktree-i1055-console-ux"   # 서버가 정한다
    assert o["typing"] is True and o["hist"] == "/code?q=1055"
    assert o["noneC"] is False and o["noneE"] is True and o["fq"] == "develop"   # 걸린 것 없는 카드는 한 줄
    assert o["top"] is False and o["bodies"] == [True, True] and o["zero"] == "0개 걸림"   # 둘 다 비면 카드 위 하나
    assert o["count0"] == "브랜치 0건"
    assert o["cleared"] == "" and o["topAfter"] is True and o["typing2"] is False
    assert o["pickIdle"] == "" and o["histIdle"] == "/code"
    assert o["idlePd"] is True and o["idleHref"] == "/code/edge/for-1055x/changes"   # 안 친 채 고른 줄은 그 주소로


def test_landing_js_files_fetch_after_delay_and_min_chars():
    # 파일 찾기 쉬는 시간은 300 — 거르기 모듈의 주소 맞춤 타이머(150ms)와 가르려고
    js = _DOM + _js() + r"""
var location={href:'http://h/code',pathname:'/code',search:'',hash:''};var history={state:null,replaceState:function(){}};
function ft(){return tms.filter(function(m){return m===300;}).length;}
var asked=[];
function fetch(u){asked.push(u);return Promise.resolve({ok:true,headers:{get:function(k){return k==='X-Total'?'4':null;}},
  text:function(){return Promise.resolve('<a data-repo="edge" data-lfile href="/f">f</a>');}});}
var root=new El({'data-land':'','data-files-min':'2','data-files-delay':'300'}),
    inp=new El({'data-wd-filter':'','data-wd-find':'','data-delay':'0'},'INPUT'),grid=new El({'data-lgrid':''}),top=new El({'data-lempty':''}),
    c=new El({'data-lcard':'edge','data-lfiles-q':'/code/files?repo=edge'}),hit=new El({'data-lhit':''}),
    body=new El({'data-lbody':''}),files=new El({'data-lfiles':''}),wait=new El({'data-lwait':''}),
    short=new El({'data-lshort':''}),none=new El({'data-lnone':''});
root.appendChild(inp);root.appendChild(top);root.appendChild(grid);grid.appendChild(c);c.appendChild(hit);c.appendChild(body);
body.appendChild(none);body.appendChild(wait);body.appendChild(short);body.appendChild(files);
window.WDFind.landing(root);
function type(v){inp.value=v;inp.listeners.input.forEach(function(f){f({target:inp});});}
var out={};
type('a'); out.short=short.hidden; out.timers=ft(); out.none=none.hidden; out.top=top.hidden;
type('ap'); out.wait=wait.hidden; out.top2=top.hidden; out.timers2=ft(); out.asked0=asked.length;
timers[tms.lastIndexOf(300)]();
RST(function(){
  out.asked=asked; out.hit=hit.textContent; out.files=files.hidden; out.wait2=wait.hidden;
  console.log(JSON.stringify(out));
},30);
"""
    o = _node(js)
    assert o["short"] is False and o["timers"] == 0                             # 2자 밑이면 묻지 않는다
    assert o["none"] is True and o["top"] is False                              # 카드 하나뿐이라 카드 위가 말한다
    assert o["wait"] is False and o["top2"] is True and o["timers2"] == 1 and o["asked0"] == 0   # 쉬는 시간 뒤에
    assert o["asked"] == ["/code/files?repo=edge&q=ap"]
    assert o["hit"] == "4개 걸림" and o["files"] is False and o["wait2"] is True


def test_landing_js_files_pending_asks_again():
    """이슈 #20091 — 파일 목록을 다른 요청이 만드는 중이면(`X-Pending`) 「준비 중」 줄을 두고 잠시 뒤 같은 글로 다시 묻는다.
    전에는 한 번 묻고 말아서 글을 다시 치기 전까지 「준비 중」이 남고, 걸린 것이 없어도 0건 줄이 서지 않았다."""
    js = _DOM + _js() + r"""
var location={href:'http://h/code',pathname:'/code',search:'',hash:''};var history={state:null,replaceState:function(){}};
var asked=[],pend=true;
function fetch(u){asked.push(u);var p=pend;return Promise.resolve({ok:true,
  headers:{get:function(k){return k==='X-Pending'?(p?'1':null):(k==='X-Total'?'0':null);}},
  text:function(){return Promise.resolve(p?'<p>파일 목록 준비 중</p>':'');}});}
var root=new El({'data-land':'','data-files-min':'2','data-files-delay':'300'}),
    inp=new El({'data-wd-filter':'','data-wd-find':'','data-delay':'0'},'INPUT'),grid=new El({'data-lgrid':''}),top=new El({'data-lempty':''}),
    c=new El({'data-lcard':'edge','data-lfiles-q':'/code/files?repo=edge'}),hit=new El({'data-lhit':''}),
    body=new El({'data-lbody':''}),files=new El({'data-lfiles':''}),wait=new El({'data-lwait':''}),
    short=new El({'data-lshort':''}),none=new El({'data-lnone':''});
root.appendChild(inp);root.appendChild(top);root.appendChild(grid);grid.appendChild(c);c.appendChild(hit);c.appendChild(body);
body.appendChild(none);body.appendChild(wait);body.appendChild(short);body.appendChild(files);
window.WDFind.landing(root);
function type(v){inp.value=v;inp.listeners.input.forEach(function(f){f({target:inp});});}
var out={};
type('zq');
timers[tms.lastIndexOf(300)]();
RST(function(){
  out.top1=top.hidden; out.asked1=asked.length; out.retry=tms.filter(function(m){return m>300;}).length;
  pend=false;
  var t=timers.slice(),m=tms.slice();timers=[];tms=[];
  t.forEach(function(f,i){if(m[i]>300)f();});
  t=timers.slice();m=tms.slice();timers=[];tms=[];
  t.forEach(function(f,i){if(m[i]===300)f();});
  RST(function(){
    out.asked=asked; out.top2=top.hidden; out.files=files.hidden; out.retry2=tms.filter(function(m){return m>300;}).length;
    console.log(JSON.stringify(out));
  },30);
},30);
"""
    o = _node(js)
    assert o["top1"] is True and o["asked1"] == 1 and o["retry"] == 1           # 준비 중이면 0건 줄을 안 세우고 다시 물을 타이머
    assert o["asked"] == ["/code/files?repo=edge&q=zq"] * 2                     # 같은 글로 다시 묻는다
    assert o["top2"] is False and o["files"] is True and o["retry2"] == 0       # 다 만들어지면 0건 줄이 서고 더 안 묻는다


def test_landing_js_swap_keeps_selected_row_by_identity():
    """C34(라이브 측정) — 받기 조각이 줄을 갈아 끼운 뒤에는 같은 자리가 아니라 같은 줄(`data-repo`·`data-ref`)을 다시
    고른다. 새 브랜치가 맨 위에 끼어도 고른 줄이 이웃 줄로 미끄러지지 않고, 그 줄이 사라지면 자리를 지킨다."""
    js = _DOM + _js() + r"""
var location={href:'http://h/code',pathname:'/code',search:'',hash:''};var history={state:null,replaceState:function(){}};
var docL=[];document.addEventListener=function(t,f){if(t==='wd:fetch-swapped')docL.push(f);};
var root=new El({'data-land':''}),inp=new El({'data-wd-filter':'','data-wd-find':'','data-delay':'0'},'INPUT'),
    pick=new El({'data-lpick':''},'INPUT'),grid=new El({'data-lgrid':''}),
    c=new El({'data-lcard':'edge'}),body=new El({'data-lbody':''});
root.appendChild(inp);root.appendChild(pick);root.appendChild(grid);grid.appendChild(c);c.appendChild(body);
function grp(names){
  body.kids.forEach(function(k){k.parentNode=null;});body.kids=[];
  var g=new El({'data-fgrp':'remote','data-open':'0','data-find-open':'0','data-g':'mates'}),h=new El({'data-fhead':''});
  body.appendChild(g);g.appendChild(h);
  return names.map(function(n){return h.appendChild(new El({'data-f':n,'data-ref':'origin/'+n,'data-repo':'edge','href':'/x/'+n},'A'));});
}
grp(['for-a','for-b','for-c']);
window.WDFind.landing(root);
function type(v){inp.value=v;inp.listeners.input.forEach(function(f){f({target:inp});});}
function key(k){var ev={key:k,preventDefault:function(){},stopPropagation:function(){}};inp.listeners.keydown.forEach(function(f){f(ev);});}
function swap(){docL.forEach(function(f){f({detail:{el:c}});});}
function on(){return grid.walk().filter(function(r){return r.hasAttribute('data-repo')&&r.classList.contains('on');}).map(function(r){return r.getAttribute('data-ref');});}
var out={};
type('for');key('ArrowDown');key('ArrowDown');out.before=on();out.pick0=pick.value;
grp(['for-new','for-a','for-b','for-c']);swap();out.after=on();out.pick1=pick.value;
grp(['for-new','for-a','for-b']);swap();out.gone=on();
console.log(JSON.stringify(out));
"""
    o = _node(js)
    assert o["before"] == ["origin/for-c"] and o["pick0"] == "edge:origin/for-c"
    assert o["after"] == ["origin/for-c"] and o["pick1"] == "edge:origin/for-c"   # 새 줄이 위에 끼어도 같은 줄
    assert len(o["gone"]) == 1                                                     # 사라지면 자리를 지킨다(끝으로 당김)


def test_landing_js_enter_sends_form_typed_or_empty():
    """「열기」 단추를 뗀 뒤(이슈 #20007 판 3 결정 이력 6) — 글이 있는 Enter 는 공용 모듈의 `top` 이, 빈 칸 Enter 는 랜딩
    칸 안 키가 GET 폼을 보낸다(`requestSubmit` — 제출 듣개가 고른 줄을 판정한다). 모듈은 검색 창을 열지 않는다."""
    js = _DOM + _js() + r"""
var location={href:'http://h/code',pathname:'/code',search:'',hash:''};var history={state:null,replaceState:function(){}};
var root=new El({'data-land':''}),form=new El({'data-lform':''},'FORM'),
    inp=new El({'data-wd-filter':'','data-wd-find':'','data-delay':'0'},'INPUT'),pick=new El({'data-lpick':''},'INPUT'),
    grid=new El({'data-lgrid':''}),c=new El({'data-lcard':'edge'}),body=new El({'data-lbody':''}),
    g=new El({'data-fgrp':'local','data-open':'0','data-find-open':'0'}),h=new El({'data-fhead':''});
root.appendChild(form);form.appendChild(inp);form.appendChild(pick);root.appendChild(grid);grid.appendChild(c);
c.appendChild(body);body.appendChild(g);g.appendChild(h);
h.appendChild(new El({'data-f':'i13-feat','data-ref':'i13-feat','data-repo':'edge','href':'/x'},'A'));
var sent=[],sw=0;window._sw={open:function(){sw++;}};
form.requestSubmit=function(){var ev={pd:false,preventDefault:function(){this.pd=true;}};
  form.listeners.submit.forEach(function(f){f(ev);});sent.push([inp.value,pick.value,ev.pd]);};
window.WDFind.landing(root);
function key(k){var ev={key:k,pd:false,preventDefault:function(){this.pd=true;},stopPropagation:function(){}};
  inp.listeners.keydown.forEach(function(f){f(ev);});return ev;}
var out={};
out.emptyPd=key('Enter').pd; out.empty=sent.slice();
inp.value='#13';inp.listeners.input.forEach(function(f){f({});});
out.typedPd=key('Enter').pd; out.all=sent; out.sw=sw;
console.log(JSON.stringify(out));
"""
    o = _node(js)
    assert o["emptyPd"] is True and o["empty"] == [["", "", False]]          # 빈 칸 — 폼 그대로(서버가 첫 저장소 기준)
    # 글 — 번호 앞자리 규칙으로 i13-feat 이 걸려 골라지고 pick 을 싣고 폼 그대로
    assert o["typedPd"] is True and o["all"][1] == ["#13", "edge:i13-feat", False]
    assert o["sw"] == 0
