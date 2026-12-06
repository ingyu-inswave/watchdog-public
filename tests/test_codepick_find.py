"""/o 찾기 칸·원격 묶음·원격 보기 줄(이슈 #1374 Task 6 — spec 5.5·5.13, 결정 9·14·20·21·22·43·44·45·47·56·62·66·76·77·
78·91·97, Review Focus 2·4·5).

지키는 것. ① 화면 순서는 찾기 → 받기 상태 → 원격 보기 → 팀원 요약 → 워크트리 → 팀원 묶음이다. ② 원격 줄을 누르거나
Enter 를 치는 길은 변경 화면 GET 이고 원격 보기를 바꾸는 것은 이름 붙은 POST 단추뿐이다. ③ 원격 보기 워크트리는
「기타 (detached)」 에서 빠져 원격 보기 줄이 되고, 바꾸는 중·확인 기다림·바꾸지 못함과 HEAD 를 모르는 상태를 말한다.
④ 팀원 브랜치가 없는 저장소·받기 실패·팀 모드에서도 화면이 선다. ⑤ 거르기 규칙 하나가 node 위에서 실제로 돈다.
저장소는 임시 bare origin 과 복제본(결정 86, `helpers.remote_pair`)뿐이다.
"""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codepick  # noqa: E402
import codeseen  # noqa: E402
import config  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import remotebranch  # noqa: E402
import remoteview  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

git = helpers.git
KEY = "edge"
NET_ERR = "fatal: unable to access 'https://x/': Could not resolve host: x"


def _rc(path, *args):
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


class _Pair:
    def __init__(self, p, net):
        self.origin, self.mine, self.mate, self.net = p.origin, p.mine, p.mate, net
        self.shas = {}


def _push(pair, branch, files, msg, **kw):
    sha = helpers.mate_push(pair, branch, files, msg, **kw)
    git(pair.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()
    pair.shas[branch] = sha
    return sha


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """내 복제본 `mine`(EdgeSquare 자리) — 워크트리 둘(i13-feat·i22-docs)·detached 하나(gate), 팀원 브랜치 둘
    (for-meritz·for-hana-edms), 내 원격 브랜치 하나(my-wip, 같은 이름 로컬 없음)."""
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, KEY, str(p.mine))
    monkeypatch.setattr(remoteview, "_spawn", lambda fn: fn())
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    monkeypatch.setattr(fetchstate, "kick", lambda key: None)
    net = {"down": False}

    def fake_fetch_now(keys):
        out = {}
        for k in keys:
            runner = (lambda pth, *a: (128, NET_ERR)) if net["down"] else _rc
            fetchstate.fetch(k, config.merge_repo(k)["path"], runner)
            out[k] = fetchstate.state(k)["fetch_no"]
        return out
    monkeypatch.setattr(fetchstate, "fetch_now", fake_fetch_now)
    pr = _Pair(p, net)
    wt = p.mine / ".worktrees"
    git(p.mine, "worktree", "add", "-q", "-b", "i13-feat", str(wt / "i13-feat"))
    git(p.mine, "worktree", "add", "-q", "-b", "i22-docs", str(wt / "i22-docs"))
    git(p.mine, "worktree", "add", "-q", "--detach", str(wt / "gate"))
    git(p.mine, "checkout", "-q", "-b", "my-wip")
    (p.mine / "w.txt").write_text("w\n")
    git(p.mine, "add", "w.txt")
    git(p.mine, "commit", "-q", "-m", "내 작업 중")
    git(p.mine, "push", "-q", "origin", "my-wip")
    git(p.mine, "checkout", "-q", "develop")
    git(p.mine, "branch", "-q", "-D", "my-wip")
    _push(pr, "for-meritz", {"m.txt": "1\n"}, "메리츠 화면 고침")
    _push(pr, "for-hana-edms", {"h.txt": "1\n"}, "edms 연동 손황호")
    return pr


def _create_view(pair, branch="for-meritz"):
    n, msg = remoteview.start_switch(KEY, f"origin/{branch}", "", "/o")
    assert msg == "" and remoteview.load(KEY)["last_job"]["state"] == "done"
    return n


def _markup(html):
    """쪽의 표시 글 — 인라인 `<style>`·`<script>` 몸을 걷는다(그 안의 클래스 이름은 부품이 아니다)."""
    return re.sub(r"<(style|script)\b[^>]*>.*?</\1>", "", html, flags=re.S)


def _grp(html, gid):
    """`data-g="<gid>"` 묶음의 HTML(다음 묶음 앞까지)."""
    html = _markup(html)
    i = html.index(f'data-g="{gid}"')
    j = html.find('class="pkgrp"', i + 1)
    return html[i:j if j > 0 else len(html)]


def _set_job(**job):
    st = remoteview.load(KEY)
    st["last_job"] = {"boot": remoteview.BOOT, "steps": [], **job}
    remoteview.save(KEY, st)


# ── 순서·칸(결정 47·77) ────────────────────────────────────────────────────

def test_o_order_find_status_view_summary_worktrees_teammates(pair):
    _create_view(pair)
    html = codepick.render()
    marks = ['data-wd-filter', 'data-fs-slot="state_html"', 'data-g="view"', 'class="row pksum"',
             'data-g="wt"', 'data-g="other"', 'id="pkmates-edge"', 'data-g="mine"']
    pos = [html.index(m) for m in marks]
    assert pos == sorted(pos), list(zip(marks, pos))
    assert "원격 브랜치 목록" in html and "지금 받기" in html


def test_o_zero_line_is_the_shared_one_right_after_the_box(pair):
    """0건(이슈 #20007 판 3 판단 29) — 칸 바로 뒤 공용 0건 줄 하나(「워크트리가」, 숨은 채)가 글과 검색 창 단추를 말하고,
    칸마다 빈 상태(`data-fempty`)는 받기 상태와 「지금 받기」만 든다(옛 「「q」 — … 어디에도 없다」 줄은 없다). 어느 탭에도
    걸린 줄이 없을 때만 켜는 것은 codepick.js `zero` 몫이다."""
    html = codepick.render()
    box = html.index("data-wd-fbox")
    z = html.index('<div class="fbox-zero" data-wd-fzero data-subj="워크트리가" hidden>')
    assert box < z < html.index('pkpane" data-i=') and html.count('<div class="fbox-zero"') == 1
    assert '<span data-fq>' not in html and '— 워크트리 이름 어디에도 없다.</p>' not in html
    assert "zero:function()" in ui.CODEPICK_JS and "anyHit" in ui.CODEPICK_JS


def test_o_has_no_autofocus_and_field_is_filter_box(pair):
    """칸은 공용 거르기 칸(`ui.filter_box`, 이슈 #20007 판 3) — 이름이 없고(`name=q` 를 뗐다) `/` 는 `data-wd-find`,
    `f` 는 `data-wd-filter` 로 온다. 쪽은 보이는 찾기 칸 화면(`findbox`)이라 머리 검색 단추의 `/` 표식이 없다."""
    html = codepick.render(q="meritz")
    tag = re.search(r'<input type="search" data-wd-filter[^>]*>', html).group(0)
    assert "name=" not in tag and "data-wd-find" in tag and 'data-unit="워크트리"' in tag
    assert 'placeholder="워크트리·브랜치 거르기"' in tag and 'aria-label="워크트리·브랜치 거르기"' in tag
    assert 'value="meritz"' in tag and f'data-delay="{remotebranch.FIND_DELAY_MS}"' in tag
    assert "찾기</label>" not in html and "pkfind" not in html                 # 옛 「찾기」 레이블 칸이 없다
    assert not re.search(r"<[^>]*\sautofocus[\s>=]", html) and ".focus()" not in ui.CODEPICK_JS
    assert "input[data-wd-find]" in ui.KEYS_JS                 # `/` → focusSearch 가 이 칸을 찾는다(C34)
    assert html.index(ui.FILTERBOX_JS) < html.index(ui.CODEFIND_JS) < html.index(ui.CODEPICK_JS)
    # 칸은 폼 밖이다 — Enter 가 아무것도 보내지 않는다
    i = html.index("data-wd-filter")
    assert html.rfind("<form", 0, i) < html.rfind("</form>", 0, i) or "<form" not in html[:i]


def test_main_checkout_pill_replaces_star(pair):
    html = codepick.render()
    assert "★" not in html
    assert '<span class="pill idle">본체</span> <span data-fi="0">mine</span>' in html


def test_remote_view_row_lifted_out_of_detached_group(pair):
    _create_view(pair)
    rows = codepick.repo_rows(str(pair.mine))
    assert [r["kind"] for r in rows if r["slug"] == "remote-view-edge"] == ["view"]
    html = codepick.render()
    other = _grp(html, "other")
    assert "gate" in other and "remote-view-edge" not in other
    view = _grp(html, "view")
    assert 'class="row pkrow pkview"' in view and ">for-meritz<" in view
    assert f'data-href="{ui.url("/o/remote-view-edge")}"' in view
    assert "브랜치를 모른다" not in view


def test_remote_view_recognised_by_path_even_when_head_got_a_branch(pair):
    """머지 전 리뷰 — spec 5.1 은 자리(`path_for`)로 알아본다. 사람이 셸에서 브랜치를 붙여도 원격 보기 줄이다."""
    _create_view(pair)
    git(remoteview.path_for(KEY), "checkout", "-q", "-b", "hand-made")
    rows = codepick.repo_rows(str(pair.mine))
    assert [r["kind"] for r in rows if r["slug"] == "remote-view-edge"] == ["view"]
    html = codepick.render()
    assert "remote-view-edge" not in _grp(html, "wt")
    assert 'class="row pkrow pkview"' in _grp(html, "view")


def test_remote_view_row_markers_switching_waiting_failed(pair):
    _create_view(pair)
    remoteview.start_switch(KEY, "origin/for-hana-edms", "", "/o")      # 둘째 바꾸기 → 확인 기다림
    st = remoteview.load(KEY)
    assert st["last_job"]["state"] == "wait_confirm" and st["prev"] is None
    html = _grp(codepick.render(), "view")
    assert "확인 기다림 — for-hana-edms 로" in html and "진행 보기" in html
    assert f'/o/remote-view/edge?job={st["last_job"]["no"]}' in html
    assert "직전으로" not in html                                     # 기다림에는 숨긴다

    _set_job(no=31, state="run", branch="origin/for-hana-edms")
    html = _grp(codepick.render(), "view")
    assert "바꾸는 중 — for-hana-edms 로" in html and 'class="msr spin"' in html
    assert "/o/remote-view/edge?job=31" in html and "직전으로" not in html

    st = remoteview.load(KEY)
    st["last_job"] = {"no": 32, "state": "failed", "branch": "origin/for-hana-edms", "boot": remoteview.BOOT,
                      "steps": []}
    st["last_failure"] = {"branch": "origin/for-hana-edms", "at": "2026-10-30T20:41:00", "err": "x", "why": ""}
    st["prev"] = {"branch": "origin/for-meritz", "sha": pair.shas["for-meritz"], "at": "2026-10-30T20:00:00"}
    remoteview.save(KEY, st)
    html = _grp(codepick.render(), "view")
    assert "바꾸지 못함 — for-hana-edms" in html and "까닭 보기" in html and "/o/remote-view/edge?job=32" in html
    assert "직전으로" in html and 'action="/o/remote-view/edge/switch"' in html
    assert 'name="branch" value="origin/for-meritz"' in html


def test_back_button_off_with_tooltip_when_prev_sha_missing(pair):
    _create_view(pair)
    st = remoteview.load(KEY)
    st["prev"] = {"branch": "origin/gone-branch", "sha": "f" * 40, "at": "2026-10-30T20:00:00"}
    remoteview.save(KEY, st)
    html = _grp(codepick.render(), "view")
    assert re.search(r'<button class="btn sm quiet" type="button" disabled title="남긴 커밋 ffffffffff[^"]*">', html)


def test_head_unknown_row_and_no_row_counted_as_current(pair):
    _create_view(pair)
    # 사람이 셸에서 원격 보기 HEAD 를 옮겼다(결정 97)
    git(remoteview.path_for(KEY), "checkout", "-q", "--detach", pair.shas["for-hana-edms"])
    html = codepick.render()
    view = _grp(html, "view")
    assert f"원격 보기 HEAD {pair.shas['for-hana-edms'][:10]} — 브랜치를 모른다" in view
    mates = _grp(html, "mates")
    assert ">원격 보기</span>" not in mates and "code-server 에서 열기" not in mates
    assert mates.count("원격 보기 바꿔 열기") == 2


# ── 원격 줄(결정 14·45·57·91) ──────────────────────────────────────────────

def test_teammate_row_shape_link_side_link_quiet_button(pair):
    html = _grp(codepick.render(), "mates")
    row = re.search(r'<div class="row pkrow pkremote" data-ref="origin/for-meritz".*?</form></div>', html, re.S).group(0)
    chg = ui.url("/code/edge/origin%2Ffor-meritz/changes")
    assert f'data-href="{chg}"' in row and 'data-nav="push"' in row
    assert f'<a class="row-main" href="{chg}"' in row
    assert f'<a class="pkside" href="{chg}"' in row and ">변경 보기</a>" in row
    assert '<button class="btn sm quiet" type="submit">원격 보기 바꿔 열기</button>' in row
    assert 'name="seen" value="' + pair.shas["for-meritz"] + '"' in row
    assert '<span class="fix">' in row and '<span class="ell">' in row
    assert "아직 안 봄" in row and "팀원" in row and "메리츠 화면 고침" in row
    assert row.count('data-f="') == 1 and "for-meritz\x1f팀원\x1f메리츠 화면 고침" in row


def test_current_branch_row_offers_code_server_or_same_branch_switch(pair):
    _create_view(pair)
    row = lambda h: re.search(r'data-ref="origin/for-meritz".*?(?=<div class="row pkrow|</div></div><details)',  # noqa: E731
                              h, re.S).group(0)
    html = _grp(codepick.render(), "mates")
    r = row(html)
    assert ">원격 보기</span>" in r and "code-server 에서 열기" in r and "원격 보기 바꿔 열기" not in r
    assert f'href="{ui.url("/o/remote-view-edge")}"' in r
    _push(pair, "for-meritz", {"m.txt": "2\n"}, "메리츠 더")           # 끝이 cur.sha 보다 앞섰다
    r = row(_grp(codepick.render(), "mates"))
    assert "code-server 에서 열기" not in r and "원격 보기 바꿔 열기" in r
    assert 'name="branch" value="origin/for-meritz"' in r


def test_row_click_and_enter_never_post(pair):
    """결정 91 — 줄의 `data-href`·본문 링크·곁 링크는 모두 변경 화면 GET 주소이고, POST 는 단추 폼뿐이다."""
    html = codepick.render()
    for m in re.finditer(r'<div class="row pkrow pkremote"(.*?)>', html):
        href = re.search(r'data-href="([^"]+)"', m.group(1)).group(1)
        assert href.startswith(ui.url("/code/edge/")) and href.endswith("/changes")
    forms = re.findall(r'<form method="post" action="([^"]+)"', html)
    assert set(forms) <= {ui.url("/code/fetch"), ui.url("/o/remote-view/edge/switch")}
    js = ui.CODEPICK_JS
    assert "location.href=h" in js and "data-nav')==='push'" in js
    assert ".submit(" not in js and "fetch(" not in js


def test_row_targets_and_side_link_leave_state_file_and_head_alone(pair):
    _create_view(pair)
    before_state, before_head = json.dumps(remoteview.load(KEY), sort_keys=True), remoteview.head(KEY)
    html = codepick.render()
    targets = set(re.findall(r'<a class="(?:row-main|pkside)" href="([^"]+)"', _grp(html, "mates")))
    assert targets
    with LiveConsole() as c:
        for t in sorted(targets):
            code, _body = c.get(t)
            assert code in (200, 404), (t, code)
    assert json.dumps(remoteview.load(KEY), sort_keys=True) == before_state
    assert remoteview.head(KEY) == before_head


def test_numbers_only_on_visible_worktree_rows(pair):
    _create_view(pair)
    html = codepick.render()
    nums = re.findall(r'<span class="pknum">(\d*)</span>', html)
    assert nums == ["1", "2", "3", "4"]                               # 본체·i13·i22·gate — 원격 줄·원격 보기는 번호 없음
    for gid in ("view", "mates", "mine"):
        assert "pknum" not in _grp(html, gid)
    js = ui.CODEPICK_JS
    assert "function renumber()" in js and ".pkrow.pkwt" in js and "open(wts()[parseInt(k,10)-1])" in js


def test_o_no_teammate_group_in_repo_without_teammates(tmp_path, monkeypatch):
    """Review Focus 5 · 결정 9 — 원격이 모두 내 것이면 팀원 묶음·요약 줄이 서지 않는다(받기 상태 줄은 선다)."""
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, KEY, str(p.mine))
    git(p.mine, "push", "-q", "origin", "develop:mine-only")
    git(p.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()
    html = _markup(codepick.render())
    assert 'data-g="mates"' not in html and "pksum" not in html and "pkmates-" not in html
    assert 'data-g="mine"' in html and "원격 브랜치 목록" in html


def test_o_renders_when_fetch_fails(pair):
    """Review Focus 2 — origin 에 못 닿은 받기 뒤에도 목록이 서고 받기 실패는 주의 줄 하나로만 말한다."""
    pair.net["down"] = True
    fetchstate.fetch_now([KEY])
    html = codepick.render()
    assert "origin 에 못 닿았다" in html and 'class="fsfail"' in html
    assert 'data-g="mates"' in html and "for-meritz" in html


def test_o_renders_when_origin_missing(tmp_path, monkeypatch):
    """origin 리모트가 없는 저장소 — 원격 줄은 없고 받기 상태 줄은 선다."""
    r = tmp_path / "solo"
    r.mkdir()
    git(r, "init", "-q", "-b", "develop")
    git(r, "commit", "-q", "--allow-empty", "-m", "i")
    helpers.use_repo(monkeypatch, KEY, str(r))
    fetchstate.fetch(KEY, str(r), _rc)
    html = codepick.render()
    assert "원격 브랜치 목록" in html and 'data-g="mates"' not in html and ">solo<" in html


def test_fetched_param_draws_sentence_once(pair):
    """결정 17 — `fetched` 번호가 그 저장소의 마지막 받기일 때만 결과 문장과 「방금 받음」이 선다."""
    _push(pair, "for-meritz", {"m.txt": "3\n"}, "메리츠 셋째")
    git(pair.mine, "update-ref", "refs/remotes/origin/for-meritz", pair.shas["for-meritz"] + "~1")
    remotebranch.invalidate()
    got = fetchstate.fetch_now([KEY])
    html = codepick.render(fetched=f"{KEY}:{got[KEY]}")
    assert html.count('class="fsres"') == 1 and "지금 받기" in html
    assert "방금 받음 1개" in html and '<span class="pill ok">방금 받음</span>' in html
    assert codepick.render(fetched=f"{KEY}:{got[KEY] - 1}").count('class="fsres"') == 0
    assert codepick.render().count('class="fsres"') == 0


def test_fetch_fragment_keys(pair):
    fetchstate.fetch_now([KEY])
    frag = codepick.fetch_fragment(KEY, {})
    assert set(frag) == {"state_html", "summary_html", "group_html", "tabs_html"}
    assert "원격 브랜치 목록" in frag["state_html"] and "팀원 브랜치 2개" in frag["summary_html"]
    assert 'data-g="mates"' in frag["group_html"] and 'data-g="mine"' in frag["group_html"]
    assert frag["tabs_html"].startswith("EdgeSquare") and 'class="pkcnt"' in frag["tabs_html"]
    assert fetchstate.SCREENS["o"] is codepick.fetch_fragment
    code, obj = fetchstate.state_json({"repo": [KEY], "screen": ["o"], "since": ["0"]})
    assert code == 200 and "group_html" in obj and "frag_err" not in obj


def test_seen_counts_drawn_cached_or_waiting(pair, monkeypatch):
    """결정 81 — 본 기록이 있는 줄은 셈 글(예산 안이면 바로, 넘으면 「세는 중」 + `data-seen-b`), 없으면 「아직 안 봄」."""
    conn = tracker.connect()
    try:
        codeseen.record(conn, KEY, "origin/for-meritz", pair.shas["for-meritz"])
        codeseen.record(conn, KEY, "origin/for-hana-edms", pair.shas["for-hana-edms"])
    finally:
        conn.close()
    _push(pair, "for-meritz", {"m2.txt": "x\n"}, "메리츠 넷째")
    html = _grp(codepick.render(), "mates")
    assert "본 뒤 1커밋 · 1파일" in html and "본 뒤 새 커밋 없음" in html
    summary = codepick.render()
    assert "본 뒤 올라온 것 1개 · 아직 안 본 것 0개" in summary
    assert html.index("origin/for-meritz") < html.index("origin/for-hana-edms")   # 본 뒤 올라온 것 먼저(결정 29)
    codeseen._reset()
    monkeypatch.setattr(codeseen, "COUNTS_BUDGET_SEC", 0.0)
    html = codepick.render()
    assert '<span class="seenc wait" data-seen-b="origin/for-meritz">세는 중</span>' in html
    assert 'data-seencounts="/code/seen-counts?repo=edge"' in html
    assert f'data-retry-max="{remotebranch.SEEN_RETRY_MAX}"' in html


def test_route_o_passes_q_and_fetched_and_kicks(pair, monkeypatch):
    kicked = []
    monkeypatch.setattr(fetchstate, "kick", kicked.append)
    with LiveConsole() as c:
        code, html = c.get("/o?q=meritz&fetched=edge:0")
    assert code == 200 and kicked == [KEY]
    assert re.search(r'<input type="search" data-wd-filter[^>]*value="meritz"', html)


# ── node: 맞춤 규칙·거르기(결정 5·20, Review Focus 4) ─────────────────────────

def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — codefind.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_codefind_match_rule():
    js = ("var window={};" + ui.CODEFIND_JS + r"""
var M=window.WDFind.match, out={};
out.all_terms = M('meritz 고침', ['for-meritz','팀원','메리츠 화면 고침']);
out.missing  = M('meritz edms', ['for-meritz','팀원','메리츠 화면 고침']);
out.caseless = M('MERITZ', ['for-Meritz','a','b']);
out.author   = M('손황호 edms', ['for-hana-edms','손황호','연동']);
out.local_br = M('feat', ['i13-feat','x'], {local:true});
out.local_no = M('팀원', ['i13-feat','x'], {local:true});
out.across   = M('meritz팀원', ['for-meritz','팀원','']);
out.empty    = M('  ', ['a','b']);
out.num_hash = M('#13', ['i13-feat','x'], {local:true});
out.num_pre  = M('#10', ['worktree-i1055-console-ux','a','b']);
out.num_mid  = M('#55', ['worktree-i1055-console-ux','a','b']);
out.num_subj = M('#1374', ['for-x','a','고침 #1374 끝']);
out.num_auth = M('#7', ['for-x','user7','b']);
console.log(JSON.stringify(out));
""")
    o = _node(js)
    assert o["all_terms"]["ok"] and not o["all_terms"]["name"]            # 이름 밖(제목)에서도 걸린다 — 정렬은 뒤
    assert o["all_terms"]["marks"] == [[4, 10]]
    assert not o["missing"]["ok"]
    assert o["caseless"]["ok"] and o["caseless"]["name"]
    assert o["author"]["ok"] and not o["author"]["name"] and o["author"]["fmarks"][1] == [[0, 3]]
    assert o["local_br"]["ok"] and o["local_br"]["name"]
    assert not o["local_no"]["ok"]                                       # 로컬 줄은 이름만 본다
    assert not o["across"]["ok"]                                         # 칸 사이를 걸치는 말은 안 맞는다
    assert o["empty"]["ok"] and o["empty"]["name"]
    # 이슈 #20007 판 3 — 공용 거르기 칸 규칙(판단 45)의 「번호 앞자리」가 더해졌다: 번호꼴 말(`#13`)은 이름 칸의 숫자 덩이가
    # 그 숫자로 시작하면 맞는다(전에는 `#` 까지 글자로 찾아 브랜치 이름에선 늘 안 맞았다). 칠하기는 `#` 를 뗀 숫자
    assert o["num_hash"]["ok"] and o["num_hash"]["name"] and o["num_hash"]["marks"] == [[1, 3]]
    assert o["num_pre"]["ok"] and o["num_pre"]["name"]                    # 1055 가 10 으로 시작 — 앞자리
    assert not o["num_mid"]["ok"]                                         # 1055 가운데의 55 는 앞자리가 아니다
    assert o["num_subj"]["ok"] and not o["num_subj"]["name"]              # 제목의 「#1374」 글자는 예전처럼 글자로 맞는다
    assert not o["num_auth"]["ok"]                                        # 번호는 이름 칸에서만 — 작성자의 숫자는 아니다


_DOM = r"""
function El(attrs){this.attrs=attrs||{};this.hidden=false;this.kids=[];this.listeners={};this.textContent='';this.innerHTML='';}
El.prototype.getAttribute=function(k){return k in this.attrs?this.attrs[k]:null;};
El.prototype.setAttribute=function(k,v){this.attrs[k]=String(v);};
El.prototype.hasAttribute=function(k){return k in this.attrs;};
El.prototype.appendChild=function(c){var p=c.parent;if(p)p.kids=p.kids.filter(function(x){return x!==c;});this.kids.push(c);c.parent=this;return c;};
El.prototype.addEventListener=function(t,f){(this.listeners[t]=this.listeners[t]||[]).push(f);};
El.prototype.walk=function(){var o=[];this.kids.forEach(function(k){o.push(k);o=o.concat(k.walk());});return o;};
function sel(el,s){
  var m=s.match(/^\[([\w-]+)\]$/);
  return el.walk().filter(function(x){return m&&x.hasAttribute(m[1]);});
}
El.prototype.querySelectorAll=function(s){return sel(this,s);};
El.prototype.querySelector=function(s){return sel(this,s)[0]||null;};
var window={};var timers=[];function setTimeout(f){timers.push(f);return timers.length;}function clearTimeout(){}
function row(f){var r=new El({'data-f':f});return r;}
var root=new El(), g=new El({'data-fgrp':'remote','data-open':'1','data-find-open':'8'}), head=new El({'data-fhead':''}),
    fold=new El({'data-ffold':''}), body=new El({'data-fbody':''}), more=new El({'data-fmore':''});
root.appendChild(g);g.appendChild(head);g.appendChild(fold);fold.appendChild(more);fold.appendChild(body);
var a=row('for-한화\x1f팀원\x1f제목'), b=row('for-meritz\x1f한사람\x1f제목'), c=row('develop-x\x1f나\x1f한글 제목');
head.appendChild(a);body.appendChild(b);body.appendChild(c);
var inp=new El({'data-delay':'0'});inp.value='';
"""


def test_codefind_filters_on_composing_input_events():
    """Review Focus 4 — 한글 조합 중(isComposing) input 이벤트에도 그 자리에서 거른다. 칸 안 키만 조합 중에 비킨다."""
    js = ("" + _DOM + ui.CODEFIND_JS + r"""
var w=window.WDFind.wire(root,{input:inp}), out={};
function fire(v,comp){inp.value=v;inp.listeners.input.forEach(function(f){f({isComposing:comp,target:inp});});}
fire('한',true);
out.composing=[a.hidden,b.hidden,c.hidden]; out.timers=timers.length;
out.order=head.kids.map(function(x){return x.attrs['data-f'].split('\x1f')[0];});
fire('한화',true);
out.narrow=[a.hidden,b.hidden,c.hidden];
fire('',false);
out.back=[a.hidden,b.hidden,c.hidden]; out.head=head.kids.length; out.body=body.kids.filter(function(x){return !x.hidden;}).length;
out.fold=fold.hidden; out.more=more.textContent;
console.log(JSON.stringify(out));
""")
    o = _node(js)
    assert o["composing"] == [False, False, False] and o["timers"] == 0      # 지연 0 — 그 자리에서
    assert o["order"][0] == "for-한화"                                     # 이름에서 맞은 줄이 앞
    assert o["narrow"] == [False, True, True]
    assert o["back"] == [False, False, False] and o["head"] == 1 and o["body"] == 2
    assert o["fold"] is False and o["more"] == "2"
    pick = ui.CODEPICK_JS
    i = pick.index("find.addEventListener('keydown'")
    assert "if(e.isComposing||e.keyCode===229||" in pick[i:i + 200]
    # 거르기는 공용 모듈(web/filterbox.js)의 input 듣개가 조합 중에도 `apply` 를 부른다(이슈 #20007 판 3)
    assert "apply:function(q){filter(q,keeping);" in pick and "inp.addEventListener('input', run);" in ui.FILTERBOX_JS
    wire_src = ui.CODEFIND_JS[ui.CODEFIND_JS.index("function wire("):ui.CODEFIND_JS.index("function vis(")]
    assert "isComposing" not in wire_src                       # 거르기는 조합 중에도 돈다(랜딩 칸 안 키만 비킨다)


def test_codepick_js_field_keys_and_outside_contract():
    js = ui.CODEPICK_JS
    for needle in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "'Enter'", "' '",
                   "location.replace", "stopImmediatePropagation", "wd.codepick.tab"):
        assert needle in js, needle
    assert "addEventListener('keydown'" in js and "},true);" in js
    assert "input,textarea,select,[contenteditable],dialog[open]" in js
    i = js.index("find.addEventListener('keydown'")
    field = js[i:js.index("});", i)]
    assert "k==='ArrowDown'" in field and "k==='ArrowUp'" in field and "open(rows()[ri])" in field
    # Esc 는 공용 모듈 몫(이슈 #20007 판 3) — 값이 있으면 비우고, 빈 칸이면 칸을 떠난다
    assert "Escape" not in field and "if (inp.value) set(''); else inp.blur();" in ui.FILTERBOX_JS
    assert "e.preventDefault();e.stopPropagation();" in field
    # Enter: 빈 칸은 칸 안 키가, 글이 있으면 모듈의 `top` 이 고른 줄을 연다(워크트리는 replace 그대로 — 모듈에 주소를 안 넘긴다)
    assert "k==='Enter'&&!String(find.value||'').trim()" in field
    assert "top:function(){open(rows()[ri]);return false;}" in js
    # Enter 의 갈래: 원격 줄은 변경 화면(href), 워크트리는 code-server(replace)
    assert "if(r.getAttribute('data-nav')==='push')location.href=h;" in js and "else location.replace(h);" in js
    # 치면 맨 위가 골라진다
    assert "if(!keep)ri=0;" in js
    # 다른 탭에만 걸리면 빈 상태 대신 한 줄 알림(결정 21·44), 탭은 저절로 안 바꾼다
    assert "var only=typing&&!hits[i]&&parts.length;" in js and "tab(" not in js[js.index("function filter("):
                                                                                   js.index("if(F)wires=")]
    assert "wd:fetch-swapped" in js and "data-slug" in js and "data-ref" in js


def test_q_restored_from_url_via_replace_state():
    """주소 `q` 는 공용 거르기 모듈(web/filterbox.js)이 replaceState 로 고치고(이슈 #20007 판 3), 되살리기는 서버가 칸 값으로
    그린 것을 모듈이 붙일 때 거른다(`test_route_o_passes_q_and_fetched_and_kicks`)."""
    js = ui.CODEPICK_JS
    assert "history.replaceState" not in js and "history.replaceState(history.state, ''" in ui.FILTERBOX_JS
    assert "window.wdFilter.mount(find," in js
    # 「지금 받기」 뒤 돌아올 곳도 친 값을 따른다
    assert "form.pkfetch input[name=back]" in js


def test_codepick_js_swap_keeps_selected_row_by_identity():
    """C34(라이브 측정) — 받기 조각이 줄을 갈아 끼운 뒤에는 같은 자리가 아니라 같은 줄(`data-ref`·`data-slug`)을 다시
    고른다. 새 브랜치가 맨 위에 끼어도 이웃 줄로 미끄러지지 않고, 그 줄이 사라지면 자리를 지킨다."""
    js = r"""
function El(cls,attrs){this.cls=cls||[];this.attrs=attrs||{};this.kids=[];this.listeners={};this.parent=null;this.hidden=false;
  this.textContent='';this.innerHTML='';this.value='';var me=this;
  this.classList={toggle:function(c,on){var i=me.cls.indexOf(c);if(on&&i<0)me.cls.push(c);if(!on&&i>=0)me.cls.splice(i,1);},
    contains:function(c){return me.cls.indexOf(c)>=0;}};}
El.prototype.getAttribute=function(k){return k in this.attrs?this.attrs[k]:null;};
El.prototype.setAttribute=function(k,v){this.attrs[k]=String(v);};
El.prototype.addEventListener=function(t,f){(this.listeners[t]=this.listeners[t]||[]).push(f);};
El.prototype.appendChild=function(c){this.kids.push(c);c.parent=this;return c;};
El.prototype.walk=function(){var o=[];this.kids.forEach(function(k){o.push(k);o=o.concat(k.walk());});return o;};
El.prototype.querySelectorAll=function(s){
  if(!/^(\.[\w-]+)+$/.test(s))return [];
  var want=s.split('.').filter(Boolean);
  return this.walk().filter(function(x){return want.every(function(c){return x.cls.indexOf(c)>=0;});});};
El.prototype.querySelector=function(s){return this.querySelectorAll(s)[0]||null;};
El.prototype.closest=function(s){for(var e=this;e;e=e.parent){if(s==='[hidden],details:not([open])'&&e.hidden)return e;}return null;};
El.prototype.hasAttribute=function(k){return k in this.attrs;};
var tab=new El(['pktab'],{'data-label':'edge'}),pane=new El(['pkpane']),find=new El([],{'data-wd-filter':'','data-unit':'워크트리'}),docL={};
var document={querySelectorAll:function(s){return s==='.pktab'?[tab]:s==='.pkpane'?[pane]:[];},
  querySelector:function(s){return s==='[data-wd-filter]'?find:null;},
  addEventListener:function(t,f){(docL[t]=docL[t]||[]).push(f);}};
var window={addEventListener:function(){},WDFind:{terms:function(q){return String(q||'').split(/\s+/).filter(Boolean);},
  wire:function(){return {apply:function(){return pane.querySelectorAll('.pkrow').length;},refresh:function(){}};}}};
var location={href:'http://h/o',pathname:'/o',search:'',hash:''},history={state:null,replaceState:function(){}};
function fill(names){
  pane.kids.forEach(function(k){k.parent=null;});pane.kids=[];
  names.forEach(function(n){pane.appendChild(new El(['pkrow'],{'data-ref':'origin/'+n}));});
}
fill(['for-a','for-b','for-c']);
""" + ui.FILTERBOX_JS + ui.CODEPICK_JS + r"""
function type(v){find.value=v;find.listeners.input.forEach(function(f){f({});});}
function key(k){var ev={key:k,preventDefault:function(){},stopPropagation:function(){}};find.listeners.keydown.forEach(function(f){f(ev);});}
function swap(){(docL['wd:fetch-swapped']||[]).forEach(function(f){f({detail:{el:pane,frag:{}}});});}
function on(){return pane.querySelectorAll('.pkrow').filter(function(r){return r.classList.contains('on');}).map(function(r){return r.getAttribute('data-ref');});}
var out={};
type('for');key('ArrowDown');key('ArrowDown');out.before=on();
fill(['for-new','for-a','for-b','for-c']);swap();out.after=on();
fill(['for-new','for-a','for-b']);swap();out.gone=on();
console.log(JSON.stringify(out));
"""
    o = _node(js)
    assert o["before"] == ["origin/for-c"]
    assert o["after"] == ["origin/for-c"]                    # 새 줄이 위에 끼어도 같은 줄
    assert len(o["gone"]) == 1                               # 사라지면 자리를 지킨다(끝으로 당김)


def test_fold_summary_draws_one_arrow():
    """라이브 측정 — 「팀원 브랜치 N개 더」 접이는 `expand_more` 아이콘 하나만 그린다(브라우저 ▶ 표식을 끈다). /o 와
    /code 랜딩 두 자리가 같은 접이(`codepick._group`)를 쓴다."""
    import codeview
    for css, scope in ((codepick._STYLE_REMOTE, ".pkpane"), (codeview._LANDING_STYLE, ".lbody")):
        rule = re.search(re.escape(scope) + r" details\.fold>summary\{([^}]*)\}", css)
        assert rule and "list-style:none" in rule.group(1), scope
        assert scope + " details.fold>summary::-webkit-details-marker{display:none}" in css, scope


def test_fetchpoll_fills_seen_counts_with_capped_retries():
    js = ui.FETCHPOLL_JS
    assert "[data-seencounts]" in js and "[data-seen-b]" in js and "data-retry-max" in js
    assert "tries<max" in js and "B+path" in js
    assert "frag:o" in js                                                  # 조각 전체를 이벤트에 싣는다(탭 이름)
