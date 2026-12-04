"""원격 브랜치 변경 화면 — 비교 칸·본 기록·폴더 소제목·바이너리(이슈 #1374 Task 8 — spec 5.3·5.4·5.13, 결정 3·30·31·32·
35·37·48·50·51·52·53·54·55·73·75·81·83·88·89·90·95, C35·C38, Review Focus 3).

지키는 것. ① 같은 이름 로컬이 없는 `origin/*`(기준 자신 빼고)만 새 화면이고, 기준·로컬이 있는 원격은 지금 화면이다.
② 기본 칸은 본 기록이 있으면 「본 뒤 올라온 것」/「지난번 본 것」, 없으면 갈라진 뒤(1~300파일) 또는 마지막 커밋이다.
③ 변경 화면 GET 만 그린 끝(`to`)을 적고, 첫 GET 은 `from`·`to`·`mode` 를 `replaceState` 로 넣는다. ④ 되돌리기 뒤에는
끝이 움직일 때까지 어느 요청도 적지 않고, 「지금 본 것으로 적기」가 보류를 푼다. ⑤ 강제·나누기·까닭·커밋 줄·「이 목록
거르기」·앞 기록·폴더 소제목·바이너리 글이 결정 글대로다. ⑥ 팀 모드는 지금 화면이고 아무것도 적지 않으며 두 POST 가
404 다. 저장소는 임시 bare origin 과 복제본뿐이다(결정 86).
"""
import html
import os
import re
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeseen  # noqa: E402
import codeview  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import remotebranch  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

git = helpers.git
TOKEN = "remote-changes-token"
B = "origin/for-a"


@pytest.fixture
def rc(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, "edge", str(p.mine))
    monkeypatch.setattr(fetchstate, "kick", lambda key: None)
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    return p


def _fetch(p):
    git(p.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()
    codeview._BRANCH_MAP_CACHE.clear()


def _push(p, files, msg="고침", branch="for-a", **kw):
    sha = helpers.mate_push(p, branch, files, msg, **kw)
    _fetch(p)
    return sha


def _get(ref=B, q=None, action="changes", sub=""):
    r = codeview.handle(codeview.url("edge", ref, action, sub), {k: [v] for k, v in (q or {}).items()})
    assert r.code == 200, (r.code, str(r.body)[:400])
    return r.body


def _hist(branch=B):
    c = tracker.connect()
    try:
        return codeseen.history(c, "edge", branch)
    finally:
        c.close()


def _record(sha, branch=B):
    c = tracker.connect()
    try:
        return codeseen.record(c, "edge", branch, sha)
    finally:
        c.close()


def _seg(body):
    """비교 칸 줄 — 고른 칸 이름(aria-current)과 칸 글 셋."""
    m = re.search(r'<div class="seg"[^>]*>(.*?)</div>', body, re.S)
    assert m, "비교 칸이 없다"
    cur = re.search(r'aria-current="true"[^>]*>([^<]*)', m.group(1))
    items = [re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"<a [^>]*>(.*?)</a>", m.group(1), re.S)]
    return (cur.group(1).strip() if cur else ""), items


def _mode(body):
    m = re.search(r'<div class="seg"[^>]*>.*?<a [^>]*href="[^"]*mode=(\w+)[^"]*"[^>]*aria-current="true"', body, re.S)
    return m.group(1) if m else ""


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


# ── 기본 칸 · 기록 ────────────────────────────────────────────────────────────

def test_default_compare_is_since_with_history_else_base_or_last(rc):
    a1 = _push(rc, {"src/a.txt": "1\n", "src/b.txt": "1\n"}, "첫 일")
    body = _get()
    assert _mode(body) == "base" and "처음 보는 브랜치" in _text(body)
    cur, items = _seg(body)
    assert items[0].startswith("마지막 커밋") and items[1].startswith("develop 에서 갈라진 뒤 · 2파일")
    assert [h.sha for h in _hist()] == [a1]
    a2 = _push(rc, {"src/c.txt": "1\n"}, "둘째 일")
    body = _get()
    cur, items = _seg(body)
    assert _mode(body) == "since" and items[0] == "본 뒤 올라온 것 · 1파일"
    assert [h.sha for h in _hist()] == [a1, a2]
    body = _get()                                   # 새 커밋 없이 다시 — 지난번 본 것(a1 → a2)
    cur, items = _seg(body)
    assert _mode(body) == "again" and items[0] == "지난번 본 것 · 1파일"
    assert "본 뒤 새로 올라온 커밋이 없다" in _text(body)
    # 갈라진 뒤가 0파일(브랜치가 develop 끝 그대로)이면 처음 규칙이 마지막 커밋이다
    develop = git(rc.mine, "rev-parse", "origin/develop")
    git(rc.mate, "push", "-q", "origin", f"{develop}:refs/heads/same", author="팀원")
    _fetch(rc)
    body = _get("origin/same")
    assert _mode(body) == "last" and "처음 보는 브랜치" in _text(body)


def test_get_records_seen_tip_once_and_tree_blob_diff_do_not(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    for action, sub in (("tree", ""), ("blob", "src/a.txt"), ("log", "src/a.txt")):
        codeview.handle(codeview.url("edge", B, action, sub), {})
    codeview.handle(codeview.url("edge", B, "diff", "src/a.txt"), {"a": ["origin/develop"], "b": [a1]})
    assert _hist() == []
    _get()
    _get()
    assert [h.sha for h in _hist()] == [a1]


def test_get_with_older_to_does_not_move_seen_record_back(rc):
    """머지 전 리뷰 — 옛 탭·「변경」 칩의 옛 `to`(본 기록 맨 끝의 조상)로 열어도 본 기록은 그대로다."""
    a1 = _push(rc, {"src/a.txt": "1\n"})
    _get()
    a2 = _push(rc, {"src/b.txt": "1\n"}, "둘째 일")
    _get()
    assert [h.sha for h in _hist()] == [a1, a2]
    body = _get(q={"to": a1})
    assert [h.sha for h in _hist()] == [a1, a2]
    t = _text(body)
    assert "본 기록을 뒤로 돌리지 않았다" in t and "본 것으로 적었다" not in t
    assert "/code/seen/undo" not in body                       # 되돌릴 줄이 이 끝이 아니다
    a3 = _push(rc, {"src/c.txt": "1\n"}, "셋째 일")             # 다른 쪽 — 자손은 적는다
    _get()
    assert [h.sha for h in _hist()] == [a1, a2, a3]


def test_first_get_puts_from_to_mode_into_url_via_replace_state(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    mb = git(rc.mine, "merge-base", "origin/develop", a1)
    body = _get()
    m = re.search(r'data-rangeurl="([^"]+)"', body)
    assert m, "첫 GET 이 범위 주소를 싣지 않았다"
    u = urllib.parse.urlsplit(m.group(1).replace("&amp;", "&"))
    q = urllib.parse.parse_qs(u.query)
    assert u.path == "/code/edge/origin%2Ffor-a/changes"
    assert q == {"from": [mb], "to": [a1], "mode": ["base"]}
    assert "history.replaceState" in body
    body = _get(q={"from": mb, "to": a1, "mode": "base"})
    assert "data-rangeurl" not in body


def test_tip_moved_by_fetch_keeps_drawn_to(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    _get()
    a2 = _push(rc, {"src/later.txt": "1\n"}, "나중 일")
    mb = git(rc.mine, "merge-base", "origin/develop", a1)
    body = _get(q={"from": mb, "to": a1, "mode": "base"})
    assert "later.txt" not in body and "a.txt" in body
    assert [h.sha for h in _hist()] == [a1]                     # 화면이 정한 to 를 적는다(새 끝 a2 가 아니라)
    assert "커밋 1개가 더 왔다" in body                          # 받기가 옮긴 끝 — 한 줄과 「다시 그리기」
    redraw = re.search(r'href="([^"]*)"[^>]*>(?:(?!</a>).)*다시 그리기', body, re.S)
    assert redraw and "to=" not in redraw.group(1) and "mode=base" in redraw.group(1)
    frag = fetchstate.SCREENS["changes"]("edge", {"b": [B], "to": [a1], "from": [mb], "mode": ["base"]})
    assert frag["ahead"] == 1 and "커밋 1개가 더 왔다" in frag["head_state_html"]
    assert a2


def test_head_state_fragment_reports_ahead(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    frag = fetchstate.SCREENS["changes"]("edge", {"b": [B], "to": [a1]})
    assert frag == {"ahead": 0, "head_state_html": ""}
    _push(rc, {"src/b.txt": "1\n"})
    _push(rc, {"src/c.txt": "1\n"})
    frag = fetchstate.SCREENS["changes"]("edge", {"b": [B], "to": [a1]})
    assert frag["ahead"] == 2 and "받는 동안 이 브랜치에 커밋 2개가 더 왔다" in frag["head_state_html"]
    assert "다시 그리기" in frag["head_state_html"] and "refresh" in frag["head_state_html"]
    for bad in ({"b": ["origin/nope"], "to": [a1]}, {"b": [B], "to": ["zz"]}, {"b": ["develop"], "to": [a1]}):
        assert fetchstate.SCREENS["changes"]("edge", bad) == {"ahead": 0, "head_state_html": ""}


# ── 되돌리기 · 적기 ───────────────────────────────────────────────────────────

def _form_fields(body, action):
    m = re.search(r'<form method="post" action="[^"]*' + re.escape(action) + r'"[^>]*>(.*?)</form>', body, re.S)
    assert m, f"{action} 폼이 없다"
    return {k: html.unescape(v) for k, v in
            re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', m.group(1))}


def test_undo_then_other_request_does_not_record_until_tip_moves(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    with LiveConsole() as c:
        code, body = c.get("/code/edge/origin%2Ffor-a/changes")
        assert code == 200 and "본 것으로 적었다" in _text(body)
        f = _form_fields(body, "/code/seen/undo")
        assert f["repo"] == "edge" and f["branch"] == B and f["to"] == a1 and f["row"] == str(_hist()[-1].id)
        assert f["back"].startswith("/code/edge/origin%2Ffor-a/changes?") and "to=" + a1 in f["back"]
        code, loc, _ = c.post("/code/seen/undo", f, token=TOKEN)
        assert code == 303 and loc == f["back"]
        assert _hist() == []
        code, body = c.get("/code/edge/origin%2Ffor-a/changes")    # 다른 요청(다른 탭 흉내)
        assert code == 200 and "되돌려 뒀다" in _text(body) and "지금 본 것으로 적기" in body
        assert _hist() == []
        a2 = _push(rc, {"src/b.txt": "1\n"})
        code, body = c.get("/code/edge/origin%2Ffor-a/changes")
        assert code == 200 and [h.sha for h in _hist()] == [a2]


def test_mark_lifts_hold(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    with LiveConsole() as c:
        _code, body = c.get("/code/edge/origin%2Ffor-a/changes")
        c.post("/code/seen/undo", _form_fields(body, "/code/seen/undo"), token=TOKEN)
        _code, body = c.get("/code/edge/origin%2Ffor-a/changes")
        f = _form_fields(body, "/code/seen/mark")
        assert f["to"] == a1 and f["branch"] == B
        code, loc, _ = c.post("/code/seen/mark", f, token=TOKEN)
        assert code == 303 and loc == f["back"]
        assert [h.sha for h in _hist()] == [a1]
        _code, body = c.get("/code/edge/origin%2Ffor-a/changes")
        assert "되돌려 뒀다" not in _text(body) and "본 것으로 적혀 있다" in _text(body)
        c2 = tracker.connect()
        try:
            assert codeseen.held(c2, "edge", B) == ""
        finally:
            c2.close()


def test_post_seen_bad_token_and_team_mode(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    rid = _record(a1)
    with LiveConsole() as c:
        f = {"repo": "edge", "branch": B, "row": str(rid), "to": a1, "back": "/code"}
        assert c.post("/code/seen/undo", f)[0] == 403
        assert c.post("/code/seen/undo", f, token="nope")[0] == 403
        assert c.post("/code/seen/mark", f, token="nope")[0] == 403
        assert c.post("/code/seen/undo", dict(f, repo="nope"), token=TOKEN)[0] == 404
        assert c.post("/code/seen/mark", dict(f, to="zz"), token=TOKEN)[0] == 400
        assert c.post("/code/seen/undo", dict(f, branch="develop"), token=TOKEN)[0] == 400
        assert [h.sha for h in _hist()] == [a1]
        code, loc, _ = c.post("/code/seen/undo", dict(f, back="https://evil/x"), token=TOKEN)
        assert code == 303 and loc == "/code/edge/origin%2Ffor-a/changes"
        assert _hist() == []


@pytest.fixture
def team_mia(monkeypatch, tmp_path):
    import auth
    import people
    import sesstoken
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    c = tracker.connect()
    try:
        uid = people.add(c, "mia", role="admin")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    yield {"Cookie": f"{auth.COOKIE}={cookie}"}, csrf
    auth.clear()


def test_post_seen_is_404_in_team_mode(rc, team_mia):
    a1 = git(rc.mine, "rev-parse", "origin/develop")
    rid = _record(a1)
    cookie, csrf = team_mia
    with LiveConsole() as c:
        for action in ("/code/seen/undo", "/code/seen/mark"):
            body = urllib.parse.urlencode({"token": csrf, "repo": "edge", "branch": B, "row": str(rid), "to": a1,
                                           "back": "/code"}).encode()
            code, _h, _b = c.request("POST", action, {**cookie, "Content-Type": "application/x-www-form-urlencoded"},
                                     body)
            assert code == 404, action
    assert [h.sha for h in _hist()] == [a1]


# ── 범위 나누기 ──────────────────────────────────────────────────────────────

def test_forced_warning_and_missing_commits(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"}, "사라질 커밋")
    _get()
    git(rc.mate, "checkout", "-q", "-B", "for-a", "origin/develop", author="팀원")
    (rc.mate / "src").mkdir(exist_ok=True)
    (rc.mate / "src" / "z.txt").write_text("z\n")
    git(rc.mate, "add", "src/z.txt", author="팀원")
    git(rc.mate, "commit", "-q", "-m", "다시 쓴 커밋", author="팀원")
    git(rc.mate, "push", "-q", "--force", "origin", "for-a:for-a", author="팀원")
    _fetch(rc)
    body = _get()
    t = _text(body)
    assert _mode(body) == "since"
    assert "강제로 바뀜" in t and "본 커밋에만 있던 커밋 1개가 빠졌다" in t and a1[:10] in body and "사라질 커밋" in t
    assert "z.txt" in body and "본 커밋에서 갈라져 나온 뒤" in t


def test_only_and_dev_lists_sum_and_reason_when_only_empty(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    _get()
    # develop 에 커밋 하나, 브랜치가 develop 을 머지만 한다 → 이 브랜치 몫 0
    git(rc.mate, "checkout", "-q", "-B", "develop", "origin/develop", author="팀원")
    (rc.mate / "dev.txt").write_text("d\n")
    git(rc.mate, "add", "dev.txt", author="팀원")
    git(rc.mate, "commit", "-q", "-m", "develop 일", author="팀원")
    git(rc.mate, "push", "-q", "origin", "develop:develop", author="팀원")
    git(rc.mate, "checkout", "-q", "for-a", author="팀원")
    git(rc.mate, "merge", "-q", "--no-ff", "-m", "develop 머지", "develop", author="팀원")
    git(rc.mate, "push", "-q", "origin", "for-a:for-a", author="팀원")
    _fetch(rc)
    body = _get()
    t = _text(body)
    _cur, items = _seg(body)
    assert items[0] == "본 뒤 올라온 것 · develop 것만 1파일"
    assert "본 뒤 올라온 커밋 2개는 모두 develop 에도 있다" in t and "develop 을 이 브랜치로 머지했다" in t
    assert "이 브랜치에만 있는 커밋은 0개다" in t and "모두 develop 에도 있는 커밋이 바꿨다" in t
    # 이 브랜치 몫과 develop 몫이 함께 — 칸 수는 두 목록의 합, 다르면 괄호
    _get()
    _push(rc, {"src/own.txt": "1\n"}, "내 일")
    git(rc.mate, "checkout", "-q", "develop", author="팀원")
    (rc.mate / "dev2.txt").write_text("d\n")
    git(rc.mate, "add", "dev2.txt", author="팀원")
    git(rc.mate, "commit", "-q", "-m", "develop 일 둘", author="팀원")
    git(rc.mate, "push", "-q", "origin", "develop:develop", author="팀원")
    git(rc.mate, "checkout", "-q", "for-a", author="팀원")
    git(rc.mate, "merge", "-q", "--no-ff", "-m", "develop 머지 둘", "develop", author="팀원")
    git(rc.mate, "push", "-q", "origin", "for-a:for-a", author="팀원")
    _fetch(rc)
    body = _get()
    _cur, items = _seg(body)
    t = _text(body)
    assert items[0] == "본 뒤 올라온 것 · 2파일(이 브랜치 1)"
    assert "본 뒤 바뀐 파일 2개" in t and "그중 이 브랜치에만 있는 커밋이 바꾼 1개를 펼쳤다" in t
    assert "develop 에도 있는 커밋이 바꾼 파일 1개" in t
    fold = body[body.index("develop 에도 있는 커밋이 바꾼 파일 1개"):]
    assert "dev2.txt" in fold and "<details" in body[:body.index("develop 에도 있는 커밋이 바꾼 파일 1개")][-400:]
    assert a1


def test_commit_rows_5_header_total_and_merge_imports(rc):
    for i in range(7):
        a = _push(rc, {f"src/f{i}.txt": "1\n"}, f"일 {i}")
    mb = git(rc.mine, "merge-base", "origin/develop", a)
    body = _get()
    t = _text(body)
    assert "커밋 7개" in t and t.count("팀원 · 커밋") == 5
    m = re.search(r'href="(/git/edge/[^"]+)"[^>]*>(?:(?!</a>).)*커밋 2줄 더 — 커밋 목록 화면에서', body, re.S)
    assert m and m.group(1) == f"/git/edge/{mb}..{a}"
    assert f'href="/git/edge/{a}"' in body                             # 커밋 줄 = 그 커밋 화면(C35)
    _get()
    # develop 에 커밋 둘, 브랜치가 그것을 머지 — 머지 줄이 들여온 수를 적어 합이 맞는다
    git(rc.mate, "checkout", "-q", "-B", "develop", "origin/develop", author="팀원")
    for n in ("d1", "d2"):
        (rc.mate / f"{n}.txt").write_text(n)
        git(rc.mate, "add", f"{n}.txt", author="팀원")
        git(rc.mate, "commit", "-q", "-m", f"develop {n}", author="팀원")
    git(rc.mate, "push", "-q", "origin", "develop:develop", author="팀원")
    git(rc.mate, "checkout", "-q", "for-a", author="팀원")
    git(rc.mate, "merge", "-q", "--no-ff", "-m", "develop 머지", "develop", author="팀원")
    git(rc.mate, "push", "-q", "origin", "for-a:for-a", author="팀원")
    _push(rc, {"src/after.txt": "1\n"}, "머지 뒤 일")
    body = _get()
    t = _text(body)
    assert "커밋 4개" in t and "이 브랜치에 바로 쌓인 2줄 — 머지 커밋 줄에 들여온 커밋 수" in t
    assert "머지 커밋 · 들여온 커밋 2개" in t


def test_list_filter_appears_at_20_files(rc):
    _push(rc, {f"src/f{i:02}.txt": "1\n" for i in range(remotebranch.LIST_FILTER_MIN - 1)})
    body = _get()
    assert not re.search(r"<div[^>]*data-lfilt|<input[^>]*data-lfin", body)
    _push(rc, {"src/extra.txt": "1\n"}, branch="for-b")
    _push(rc, {f"src/g{i:02}.txt": "1\n" for i in range(remotebranch.LIST_FILTER_MIN - 1)}, branch="for-b")
    body = _get("origin/for-b")
    assert "이 목록 거르기" in body and "data-lfilt" in body and "data-lfin" in body
    assert body.count("data-lf=") == remotebranch.LIST_FILTER_MIN
    assert "WDFind" in body                                   # codefind.js 가 실린다


def test_list_filter_js_hides_rows_and_empty_folders_and_opens_folds():
    node = subprocess.run(["node", "--version"], capture_output=True, text=True)
    if node.returncode != 0:
        pytest.skip("node 없음")
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "codefind.js"),
              encoding="utf-8").read()
    harness = r"""
function El(tag,attrs){this.tagName=tag.toUpperCase();this.attrs=attrs||{};this.children=[];this.hidden=false;this.open=false;
  this.parentNode=null;this.textContent='';this.listeners={};this.value='';}
El.prototype.getAttribute=function(k){return k in this.attrs?this.attrs[k]:null;};
El.prototype.setAttribute=function(k,v){this.attrs[k]=String(v);};
El.prototype.hasAttribute=function(k){return k in this.attrs;};
El.prototype.append=function(){for(var i=0;i<arguments.length;i++){arguments[i].parentNode=this;this.children.push(arguments[i]);}return this;};
El.prototype.addEventListener=function(t,f){(this.listeners[t]=this.listeners[t]||[]).push(f);};
El.prototype.walk=function(f){this.children.forEach(function(c){f(c);c.walk(f);});};
function sel(s){var m=s.match(/^(?:(\w+))?\[([\w-]+)\]$/);return function(e){return (!m[1]||e.tagName===m[1].toUpperCase())&&e.hasAttribute(m[2]);};}
El.prototype.querySelectorAll=function(s){var out=[],f=sel(s);this.walk(function(e){if(f(e))out.push(e);});return out;};
El.prototype.querySelector=function(s){return this.querySelectorAll(s)[0]||null;};
var root=new El('div'),box=new El('div',{'data-lfilt':''}),inp=new El('input',{'data-lfin':''}),cnt=new El('span',{'data-lfcnt':''});
var rows=new El('div'),s1=new El('div',{'data-lsect':''}),r1=new El('a',{'data-lf':'src/a/alpha.txt','href':'/x1'}),
    s2=new El('div',{'data-lsect':''}),r2=new El('a',{'data-lf':'src/b/beta.txt','href':'/x2?a=1'});
var fold=new El('details',{'data-lfold':''}),rows2=new El('div'),s3=new El('div',{'data-lsect':''}),r3=new El('a',{'data-lf':'doc/alpine.md','href':'/x3'});
rows.append(s1,r1,s2,r2);rows2.append(s3,r3);fold.append(rows2);box.append(inp,cnt,rows,fold);root.append(box);
global.window=global;
global.document={querySelector:function(){return null;},querySelectorAll:function(s){return root.querySelectorAll(s);}};
"""
    run = harness + js + r"""
WDFind.lists(root);
inp.value='alp';inp.listeners.input.forEach(function(f){f();});
var out={r1:r1.hidden,r2:r2.hidden,s2:s2.hidden,s1:s1.hidden,r3:r3.hidden,open:fold.open,cnt:cnt.textContent,
  h1:r1.attrs.href,h2:r2.attrs.href};
inp.value='';inp.listeners.input.forEach(function(f){f();});
out.back={r2:r2.hidden,s2:s2.hidden,open:fold.open,cnt:cnt.textContent,h1:r1.attrs.href};
console.log(JSON.stringify(out));
"""
    p = subprocess.run(["node", "-e", run], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    import json
    o = json.loads(p.stdout)
    assert o["r1"] is False and o["r2"] is True and o["s2"] is True and o["s1"] is False and o["r3"] is False
    assert o["open"] is True and o["cnt"] == "2개 걸림" and o["h1"] == "/x1?lq=alp"
    assert o["back"] == {"r2": False, "s2": False, "open": False, "cnt": "3개", "h1": "/x1"}


def test_older_history_link_single_and_fold(rc):
    c1 = _push(rc, {"src/a.txt": "1\n"})
    c2 = _push(rc, {"src/b.txt": "1\n"})
    c3 = _push(rc, {"src/c.txt": "1\n"})
    _push(rc, {"src/d.txt": "1\n"})
    for s in (c2, c3):
        _record(s)
    body = _get()
    t = _text(body)
    assert _mode(body) == "since" and "더 앞에 본 때부터 보기" in t
    assert "커밋 2개 · 파일 2개 — 지금 범위보다 커밋 1개 · 파일 1개 더 넓다" in t
    assert f"from={c2}" in body and "<details" not in body.split("더 앞에 본 때부터 보기")[0][-300:]
    c = tracker.connect()
    try:
        c.execute("DELETE FROM code_seen")
        c.commit()
    finally:
        c.close()
    for s in (c1, c2, c3):
        _record(s)
    body = _get()
    assert "더 앞에 본 기록 2개 — 가장 앞은" in _text(body) and f"from={c1}" in body and f"from={c2}" in body


def test_base_and_local_backed_remote_keep_old_screen(rc):
    _push(rc, {"src/a.txt": "1\n"})
    body = _get("origin/develop")
    assert 'class="basebar"' in body and 'class="seg"' not in body and "다른 ref" in body
    git(rc.mine, "branch", "for-a", "origin/for-a")
    remotebranch.invalidate()
    body = _get()
    assert 'class="seg"' not in body and 'class="basebar"' in body
    assert _hist() == []
    git(rc.mine, "branch", "-D", "for-a")
    remotebranch.invalidate()
    body = _get()
    assert 'class="seg"' in body and "다른 브랜치" in body and "다른 ref" not in body
    # 기준 칸 + 「적용」은 갈라진 뒤 칸 안
    assert _mode(body) == "base" and 'class="basebar"' in body and 'name="mode" value="base"' in body


def test_base_override_in_base_tab(rc):
    a = _push(rc, {"src/a.txt": "1\n"})
    git(rc.mine, "tag", "t0", "origin/develop")
    body = _get(q={"mode": "base", "base": "t0", "to": a})
    assert _mode(body) == "base" and "t0 에서 갈라진 뒤" in _text(body) and "a.txt" in body
    body = _get(q={"mode": "base", "base": "x;rm", "to": a})
    assert "견줄 기준을 받지 않았다" in _text(body)


# ── 폴더 소제목 · 바이너리 ────────────────────────────────────────────────────

def test_folder_header_wraps_after_slash_not_ellipsis(rc):
    _push(rc, {"deep/er/path/file_name.txt": "1\n"})
    git(rc.mine, "branch", "loc", "origin/for-a")
    remotebranch.invalidate()
    for body in (_get(), _get("loc")):
        assert '<div class="sect chsect"><span class="p">deep/<wbr>er/<wbr>path/</span></div>' in body \
            or "deep/<wbr>er/<wbr>path/" in body
        style = "".join(re.findall(r"<style>(.*?)</style>", body, re.S))
        chs = "".join(re.findall(r"\.chsect[^{]*\{[^}]*\}", style))
        assert chs and "ellipsis" not in chs and "white-space:normal" in chs
        assert re.search(r"\.chlist \.stat\{[^}]*white-space:nowrap", style)
    # 공통 `.rows .sect` 규칙은 그대로다(spec 7절 끝)
    css = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "shell.css"),
               encoding="utf-8").read()
    assert "chsect" not in css


def test_binary_word_and_no_diff_attr_word(rc):
    # numstat 의 「-」는 저장소 작업 트리의 `.gitattributes` 를 읽는다(EdgeSquare 는 develop 체크아웃의 `_wpack_ -diff`)
    (rc.mine / ".gitattributes").write_text("*.dat -diff\n")
    helpers.mate_push(rc, "for-a", {"x.dat": "text but no diff\n", "logo.png": "\x89PNG\x00\x00binary"}, "바이너리")
    _fetch(rc)
    body = _get()
    t = _text(body)
    assert "바이너리" in t and "이진" not in t
    m = re.search(r'<span class="nd" title="([^"]+)">줄 수 안 셈</span>', body)
    assert m and ".gitattributes" in m.group(1)


def test_changes_for_branch_deleted_on_origin_is_404_not_500(rc):
    a1 = _push(rc, {"src/a.txt": "1\n"})
    _get()
    git(rc.mine, "update-ref", "-d", "refs/remotes/origin/for-a")
    remotebranch.invalidate()
    r = codeview.handle(codeview.url("edge", B, "changes"), {})
    assert r.code == 404
    r = codeview.handle(codeview.url("edge", B, "changes"), {"to": [a1], "mode": ["since"]})
    assert r.code == 404
    assert fetchstate.SCREENS["changes"]("edge", {"b": [B], "to": [a1]}) == {"ahead": 0, "head_state_html": ""}


def test_team_mode_changes_has_no_seen_parts_and_writes_nothing(rc, monkeypatch):
    _push(rc, {"src/a.txt": "1\n"})
    kicked = []
    monkeypatch.setattr(fetchstate, "kick", lambda key: kicked.append(key))
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    body = _get()
    for part in ('class="seg"', "본 것으로", "되돌리기", "data-fetchpoll", "data-lfilt", "원격 보기 바꿔 열기",
                 "/code/seen/", "data-rangeurl"):
        assert part not in body, part
    assert 'class="basebar"' in body and "chsect" in body
    assert _hist() == [] and kicked == []


def test_head_has_switch_button_chips_and_fetch_slot(rc):
    a = _push(rc, {"src/a.txt": "1\n"})
    body = _get()
    assert "원격 보기 바꿔 열기" in body and 'action="/o/remote-view/edge/switch"' in body
    f = _form_fields(body, "/o/remote-view/edge/switch")
    assert f["branch"] == B and f["seen"] == a and f["back"].startswith("/code/edge/origin%2Ffor-a/changes")
    assert 'target="_blank"' in body
    assert 'data-fs-slot="head_state_html"' in body and "screen=changes" in body and f"to={a}" in body
    assert '<a class="chip on"' in body and "변경</a>" in body
