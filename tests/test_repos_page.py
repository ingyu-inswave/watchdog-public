"""repos_page — `/repos` 저장소 화면(이슈 #20028 판 1 작업 2). 설계는 `specs/2026-12-07-repos-screen-mockups/decisions.md`.

그리기는 손으로 지은 판정 사전으로 재고, 자료가 흐르는 길(판정 모듈, 콘솔 라우트, 사외 접두)은 임시 DB 로 잰다."""
import datetime as dt
import json
import re
import subprocess

import pytest

import config
import icon_scan
import merge_worker
import repo_state
import repos
import repos_page
import sessguard
import tracker
import ui
from helpers import LiveConsole, write_session

NOW = dt.datetime(2026, 12, 7, 11, 0, 0)
AT = "2026-12-07T10:35:12"


def cap(s="ok", cell="됨", text="된다", href=""):
    return {"s": s, "cell": cell, "text": text, "href": href}


def fix(kind="fix", title="제목", lines=("까닭", "고칠 길"), raw="", cmd="", go=None, pick=False, todo=None):
    return {"kind": kind, "title": title, "lines": list(lines), "raw": raw, "cmd": cmd, "go": go, "pick": pick, "todo": todo}


def todo(fid="decl", pc=False, title="할 일", text="할 말"):
    return {"id": fid, "title": title, "body": text, "pc": pc}


def judged(key="aa", **over):
    caps = {"session": cap(text="~/aa 에서 뜬다"), "merge": cap(text="최근 30일 3건", href=f"/merge#lane-{key}"),
            "push": cap(cell="바로", text="머지 뒤 바로"), "deploy": cap("none", "없음", "이 저장소는 쓰지 않는다"),
            "code": cap(text="기본 브랜치 main", href=f"/code/{key}")}
    caps.update(over.pop("caps", {}))
    j = {"key": key, "name": f"이름-{key}", "github": f"own/{key}", "base": "main", "path": f"~/{key}", "team": False,
         "enabled": True, "trusted": True, "redirect": "", "folder": True, "manifest_ok": True, "sha": "e74764f0123",
         "projects": [], "state": "ok", "word": "작업 가능",
         "tail": "세션 · 머지 · push · 코드", "more": 0, "can_launch": True, "caps": caps, "fixes": [],
         "auto": [{"when": "머지할 때마다 도는 시험", "what": "머지 게이트", "cmd": "bin/t --all"},
                  {"when": "시험이 실패하면", "what": "고치는 Claude 세션", "cmd": ""}],
         "probed_at": AT, "open_issues": 4}
    j.update(over)
    return j


def body(html):
    """셸(메뉴·자산)을 뺀 이 화면 몫 — 스크립트와 스타일 글도 뺀다."""
    b = html[html.index('<div class="rs"'):]
    return re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", b, flags=re.S).split("<nav")[0]


def info(html):
    return html[html.index('class="rp-info"'):]


def order(html, *marks):
    at = [html.index(m) for m in marks]
    assert at == sorted(at), dict(zip(marks, at))


# ── 행 ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state,word,icon,cls", [
    ("ok", "작업 가능", "check_circle", "rs-c-ok"),
    ("wait", "머지 고치는 중", "schedule", "rs-c-off"),
    ("fix", "머지 막힘", "priority_high", "rs-c-warn"),
    ("nolaunch", "세션 못 띄움", "warning", "rs-c-bad"),
    ("off", "꺼짐", "pause_circle", "rs-c-off"),
])
def test_상태마다_낱말과_아이콘과_색(state, word, icon, cls):
    html = repos_page.row_html(judged(state=state, word=word, tail="꼬리 글"), "tok", now=NOW)
    head = html[:html.index('class="rp-info"')]
    assert re.search(rf'class="rp-ic"[^>]*>.*?{cls}.*?>{icon}</span>', head)
    assert f'<b class="{cls}">{word}</b> · 꼬리 글' in head


def test_점검_중은_앞_결과를_남기고_표식으로만_켠다():
    """여섯째 갈래(결정 43) — 스크립트가 `rs-busy` 만 달면 되게 글과 아이콘이 이미 행에 있다."""
    idle = repos_page.row_html(judged(), "tok", now=NOW)
    busy = repos_page.row_html(judged(), "tok", now=NOW, busy=True)
    assert "rs-busy" not in idle and 'class="rp-row rp-2 rs-r rs-busy"' in busy
    for html in (idle, busy):
        order(html, "progress_activity", "점검 중</b>", "앞 점검", "작업 가능</b>")
    assert ".rs-busy" in ui.REPOS_CSS


def test_행은_이름과_키와_표_칸_다섯():
    html = repos_page.row_html(judged("aa", more=2, tail="폴더 신뢰 없음"), "tok", now=NOW)
    assert 'data-key="repo-aa"' in html and "data-nav-item" in html and "data-rp-full" in html
    assert "<b>이름-aa</b>" in html and ">aa</span>" in html
    assert "폴더 신뢰 없음 외 2" in html                              # 「외 n」은 화면이 붙인다
    cells = html[:html.index('class="rp-info"')].split('<span class="rs-tl rs-cell')[1:]
    assert [re.search(r'class="rs-vh">([^<]+)<', c).group(1).strip() for c in cells] == ["세션", "머지", "push", "배포", "코드"]
    assert "바로" in cells[2] and "없음" in cells[3] and ">remove<" in cells[3]


def test_막힌_칸의_색은_무거움을_따른다():
    """세션은 빨강, 폴더가 있으면 나머지 막힘은 노랑, 폴더가 없으면 모두 빨강. 꺼진 저장소는 멈춤 표시다."""
    caps = {"session": cap("bad", "안 됨", "폴더 신뢰가 없다"), "push": cap("bad", "안 됨", "이 저장소를 밀지 않는다")}

    def colors(j):
        return re.findall(r'class="rs-fact"[^>]*><span class="(rs-c-\w+)">', info(repos_page.row_html(j, "tok", now=NOW)))
    assert colors(judged(state="nolaunch", caps=caps)) == ["rs-c-bad", "rs-c-ok", "rs-c-warn", "rs-c-off", "rs-c-ok"]
    gone = {k: cap("bad", "안 됨", "폴더가 없다") for k in ("session", "merge", "push", "code")}
    assert colors(judged(state="nolaunch", folder=False, caps=gone)) == ["rs-c-bad"] * 3 + ["rs-c-off", "rs-c-bad"]
    off = repos_page.row_html(judged(state="off", enabled=False, caps={
        k: cap("none", "꺼짐", "꺼져 있다") for k in ("session", "merge", "push", "code")}), "tok", now=NOW)
    assert off.count(">pause_circle<") >= 8 and "꺼져 있다" in off


def test_등록_정보의_주소_칸은_GitHub_일_때만_GitHub_다():
    """GitHub 아닌 origin 도 등록된다(이슈 #20089 작업 2) — 그 칸 이름은 「원격」이다."""
    assert "<dt>GitHub</dt><dd>own/aa</dd>" in info(repos_page.row_html(judged(), "tok", now=NOW))
    html = info(repos_page.row_html(judged(github="//gitlab.com/own/aa"), "tok", now=NOW))
    assert "<dt>원격</dt><dd>//gitlab.com/own/aa</dd>" in html and "<dt>GitHub</dt>" not in html


# ── 판 ────────────────────────────────────────────────────────────────

def test_판_차례_정상():
    html = info(repos_page.row_html(judged(), "tok", now=NOW))
    order(html, "10:35 점검한 결과", "점검 다시", "세션을 띄워 일을 맡길 수 있다", "열린 이슈 4건 보기", "이 저장소에 새 이슈 맡기기",
          "게이트·내보내기·시점 보기", "되는 일", "~/aa 에서 뜬다", "사람 없이 도는 일 2", "bin/t --all", "등록 정보", "own/aa")
    assert 'href="/issues?view=list&amp;tag=repo:aa"' in html
    assert 'href="/merge#lane-aa"' in html and 'href="/code/aa"' in html
    assert html.count("<details") == 2 and not re.search(r"<details[^>]* open", html)     # 둘 다 접혀 있다
    assert "정상 · 커밋 e74764f<" in html and "개인 저장소" in html and "<dt>프로젝트 기본</dt><dd>없음</dd>" in html


def test_판_차례_손볼_것이_있으면_상태_줄이_없다():
    j = judged(state="nolaunch", word="세션 못 띄움", tail="폴더 신뢰 없음", more=1, can_launch=False, fixes=[
        fix("bad", "세션을 못 띄운다", cmd="cd ~/aa && claude"),
        fix("fix", "머지가 막혔다", raw="schema 밖 키: a<b", go=("배치 화면 열기", "/batch")),
        fix("wait", "기다리면 된다")])
    html = info(repos_page.row_html(j, "tok", now=NOW))
    order(html, "점검한 결과", "세션을 못 띄운다", "cd ~/aa &amp;&amp; claude", "머지가 막혔다", "기다리면 된다", "열린 이슈 4건 보기",
          "되는 일")
    assert 'class="rs-st"' not in html and "세션을 띄워 일을 맡길 수 있다" not in html
    assert re.findall(r'class="rs-fix rs-f-(\w+)"', html) == ["bad", "fix", "wait"]
    assert "<summary>검사 결과 원문</summary>" in html and "schema 밖 키: a&lt;b" in html
    assert '<a class="rs-btn" href="/batch">배치 화면 열기</a>' in html
    # 세션을 못 띄워도 머지 큐 카드 바로 가기는 선다(#20168 판단 18)
    assert '<a class="rs-go" href="/settings#merge-aa"><b>게이트·내보내기·시점 보기</b>' in html
    assert 'data-copy="cd ~/aa &amp;&amp; claude"' in html
    # 「명령 복사」는 붙여 넣을 곳이 있는 기기에만 선다(결정 38)
    css = re.sub(r"\s+", "", ui.REPOS_CSS)
    assert ".rs-btn.rs-copy{display:none}" in css and "@media(pointer:fine){.rs-btn.rs-copy{display:inline-flex}" in css


def test_점검_폼은_행마다_진짜_폼이다():
    html = repos_page.row_html(judged("a-b"), "t<k", now=NOW)
    m = re.search(r'<form method="post" action="/repos/check" data-repo-check="a-b"[^>]*>(.*?)</form>', html)
    assert m and 'name="token" value="t&lt;k"' in m.group(1) and 'name="key" value="a-b"' in m.group(1)
    assert 'type="submit"' in m.group(1)
    assert "data-repo-check-all" in repos_page.render_list([judged()], "tok", now=NOW)


def test_사람_없이_도는_일이_없을_때의_글():
    none = {"auto": [], "manifest_ok": False, "state": "fix"}

    def row(**kw):
        return repos_page.row_html(judged(**kw), "t", now=NOW)
    assert "지금은 사람 없이 도는 일이 없다" in row(caps={"push": cap("bad", "막힘")}, **none)
    assert "지금 사람 없이 도는 것은 배치 push 하나다" in row(caps={"push": cap("ok", "배치")}, **none)
    # 폴더가 없으면 선언 사본에 적힌 일도 돌지 않는다
    gone = row(folder=False, caps={"push": cap("bad", "안 됨")})
    assert "지금은 사람 없이 도는 일이 없다" in gone and "bin/t --all" not in gone


def test_등록_정보의_갈래():
    def row(**kw):
        return repos_page.row_html(judged(**kw), "t", now=NOW)
    html = row(team=True, manifest_ok=False)
    assert "<dt>프로젝트 기본</dt><dd>없음</dd>" in html and "팀 저장소" in html and "<dd>깨짐</dd>" in html
    assert "안 고른 이슈" not in html                                    # 「전체 기본」이 없어 안 고른 이슈는 어느 저장소로도 안 온다(#20179 판 2)
    unbound = row(path="", folder=False, trusted=False, probed_at="", sha="", manifest_ok=False)
    assert "아직 모른다" in unbound and "아직 못 읽었다" in unbound and "아직 점검하지 않았다" in unbound
    assert "<dt>프로젝트 기본</dt><dd>프로젝트 2곳의 이슈가 여기로 온다</dd>" in row(projects=["가", "나"])


def test_열린_이슈가_없으면_그_줄도_없다():
    assert "열린 이슈" not in repos_page.row_html(judged(open_issues=0), "t", now=NOW)


def test_이름과_명령을_이스케이프한다():
    evil = "<script>alert(1)</script>"
    j = judged(name=evil, github=evil, base=evil, path=evil, sha=evil, redirect=evil, tail=evil, word=evil, projects=[evil],
               fixes=[fix(title=evil, lines=[evil], raw=evil, cmd=evil, go=(evil, "/batch"))],
               auto=[{"when": evil, "what": evil, "cmd": evil + "\n둘째"}],
               caps={"session": cap(cell=evil, text=evil)})
    html = repos_page.render_list([j], "tok", now=NOW) + repos_page.default_html(
        [j], {"unpicked": 1, "projects": [(evil, evil, "aa"), (evil, evil, ""), (evil, evil, evil)]}, evil)
    assert "<script" not in html and "&lt;script&gt;" in html


# ── 목록 머리 ─────────────────────────────────────────────────────────

def test_요약_줄과_점검_시각():
    rows = [judged("aa"), judged("bb", state="wait", probed_at="2026-12-06T20:50:00"), judged("cc", state="nolaunch"),
            judged("dd", state="fix"), judged("ee", state="off", enabled=False, probed_at="2026-11-01T09:00:00")]
    html = repos_page.render_list(rows, "tok", now=NOW)
    assert "5곳 · 세션 못 띄우는 곳 1 · 손볼 곳 1 · 기다리면 되는 곳 1 · 꺼짐 1" in html
    assert ">12-06 20:50 점검<" in html                       # 켜진 것 가운데 가장 오래된 것, 오늘이 아니면 날짜까지
    assert re.findall(r'data-key="repo-(\w+)"', html) == ["aa", "bb", "cc", "dd", "ee"]   # 등록 순
    assert html.startswith("<div data-repos")
    fine = repos_page.render_list([judged()], "tok", now=NOW)
    assert "1곳 · 모두 일할 수 있다" in fine and ">10:35 점검<" in fine
    never = repos_page.render_list([judged(), judged("bb", probed_at="")], "tok", now=NOW)
    assert ">점검하지 않은 곳 1<" in never


def test_빈_목록은_표_머리_없이_더하기_하나만():
    html = repos_page.render_list([], "tok", now=NOW)
    assert "등록된 저장소가 없다" in html and "저장소 더하기" in html and html.count('action="/repos/find"') == 1
    assert "rs-thead" not in html and "모두 점검" not in html and html.startswith("<div data-repos")


# ── 저장소를 안 고른 이슈 ─────────────────────────────────────────────

def test_안_고른_이슈_행과_판():
    """「안 정함 n」 머리와 프로젝트 기본 줄만 선다 — 「전체 기본」 글이 없다(이슈 #20179 판 2)."""
    facts = {"unpicked": 30, "projects": [("p1", "가", ""), ("p2", "나", "bb"), ("p3", "다", "")]}
    html = repos_page.default_html([judged("aa"), judged("bb")], facts, "tok")
    title = re.search(r'<span class="rs-nm"><b>(.*?)</b></span>', html).group(1)
    assert title == "안 정함 30" and "열린 이슈 30건" in html
    order(info(html), "<b>안 정함 30</b>", "세션을 띄우기 전에 이슈에서 저장소를 고른다", "기본을 정한 프로젝트 1", "<b>나</b>", "이름-bb",
          "기본 없는 프로젝트 2", ">가<", ">다<")
    assert 'data-key="unpicked"' in html and "set-default" not in html and "PC 명령" not in html
    assert re.findall(r'action="([^"]*)" data-repo-go><input type="hidden" name="token" value="tok"><input type="hidden" name="project" value="(\w+)">',
                      html) == [("/repos/project", "p2"), ("/repos/project", "p1"), ("/repos/project", "p3")]
    assert html.count("이 프로젝트의 기본") == 1 and html.count("기본 없음") == 2
    for gone in ("전체 기본", "따르는 프로젝트", "따름", "PC 의 설정 파일", "에서 뜬다"):
        assert gone not in html, gone
    assert "기본을 정한 프로젝트" not in repos_page.default_html([judged("aa")], {**facts, "projects": [("p1", "가", "")]}, "tok")
    all_own = repos_page.default_html([judged("aa")], {**facts, "projects": [("p1", "가", "zz")]}, "tok")
    assert "기본 없는 프로젝트" not in all_own and "zz</b> · 이 프로젝트의 기본" in all_own


def test_안_정한_이슈가_없으면_그렇게_말한다():
    html = repos_page.default_html([judged("bb")], {"unpicked": 0, "projects": [("p1", "가", "")]}, "tok")
    assert "<b>안 정함 0</b>" in html and "열린 이슈 없음" in html and "저장소를 안 정한 열린 이슈가 없다" in html
    assert "기본 없는 프로젝트 1" in html and "전체 기본" not in html


# ── 화면 ──────────────────────────────────────────────────────────────

@pytest.fixture
def world(tmp_path, monkeypatch):
    """저장소 둘(정상, 폴더 없음)이 등록된 임시 DB."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "aa").mkdir()
    (tmp_path / ".claude.json").write_text(json.dumps(
        {"projects": {str(tmp_path / "aa"): {"hasTrustDialogAccepted": True}}}), encoding="utf-8")
    conn = tracker.connect()
    for key in ("aa", "bb"):
        repos.add(conn, key, github=f"own/{key}", base="main")
        repos.bind(conn, key, "local", str(tmp_path / key))
        repos.store_probe(conn, "local", key, {"sha": "abc1234", "error": "", "trusted": True, "text":
                          f'schema = 1\n[repo]\nlabel = "{key}<i>"\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'})
    yield conn
    conn.close()


def test_화면이_판정을_그린다(world):
    with LiveConsole() as c:
        st, html = c.get("/repos")
    assert st == 200
    b = body(html)
    assert "2곳 · 세션 못 띄우는 곳 1" in b and "aa&lt;i&gt;" in b and "<i>" not in b
    assert re.findall(r'data-key="([\w-]+)"', b) == ["repo-aa", "repo-bb", "unpicked"]
    assert "폴더가 없다" in b and "<b>안 정함 0</b>" in b and "전체 기본" not in b      # 이슈 판정은 전체 기본을 안 따른다(#20179 판 2)
    at = [html.index(js) for js in (ui.SWIPE_JS, ui.ROWPANEL_JS, ui.REPOS_JS)]      # 밀기 엔진 → 판 → 이 화면
    assert at == sorted(at)


def test_걸음을_여는_단추의_자리(world):
    """머리에 「더하기」, 판 맨 끝에 「끄기」, 폴더가 없는 저장소의 손볼 것 칸에 「폴더 고르기」."""
    b = body(repos_page.render_page("tok"))
    order(b, "data-repo-add", 'data-key="repo-aa"', "등록 정보", "이 저장소 끄기", 'data-key="repo-bb"', "폴더가 없다", "폴더 고르기")
    assert b.count("폴더 고르기") == 1 and b.count('action="/repos/off"') == 2
    assert b.count("이 저장소에 새 이슈 맡기기") == 1                                  # 세션이 뜨는 `aa` 만
    for text in ("다시 켜기", "세션에 맡기기", "할 일로 담기", "disabled"):
        assert text not in b, text


def test_꺼진_저장소의_판_끝은_다시_켜기다():
    def end(**kw):
        return info(repos_page.row_html(judged(state="off", enabled=False, **kw), "tok", now=NOW)).split('class="rs-end"')[1]
    fine = end()
    assert 'action="/repos/preview"' in fine and 'name="kind" value="enable"' in fine and "disabled" not in fine and "끄기" not in fine
    for kw, why, pick in (({"manifest_ok": False}, "선언 파일이 깨져", False), ({"folder": False}, "폴더가 없어", True),
                          ({"folder": False, "path": ""}, "이 PC 에 묶은 폴더가 없어", True), ({"probed_at": ""}, "아직 점검하지 않아", False)):
        html = end(**kw)
        assert f"{why} 무엇이 돌지 보일 수 없다." in html and "disabled>다시 켜기<" in html, kw
        assert "/repos/preview" not in html and ("폴더 고르기" in html) is pick, kw


def test_선언이_없는_저장소는_깨짐이_아니라_게이트_없음이다():
    """결정 20089.2 — 표지 「게이트 없음 · 선언 쓰는 법」, 선언 칸은 「없음 · 게이트 없음」, 다시 켜기는 잠기지 않는다."""
    gate = {"kind": "fix", "title": "머지 전에 도는 시험이 없다", "lines": ["까닭", "쓰는 법"], "raw": "", "cmd": "",
            "code": repos.min_manifest("main"), "go": None, "pick": False,
            "todo": {"id": "manifest", "title": "이름-aa 선언 파일 올리기", "body": "할 말", "pc": False}}
    j = judged(manifest_ok=False, absent=True, state="fix", word="게이트 없음", tail="선언 쓰는 법", fixes=[gate])
    html = repos_page.row_html(j, "tok", now=NOW)
    assert "게이트 없음</b> · 선언 쓰는 법" in html
    assert "<dt>선언 파일</dt><dd>없음 · 게이트 없음</dd>" in info(html) and "깨짐" not in html
    assert ui.esc(repos.min_manifest("main")) in info(html) and "선언 복사" in info(html)
    off = info(repos_page.row_html(dict(j, state="off", enabled=False), "tok", now=NOW)).split('class="rs-end"')[1]
    assert 'name="kind" value="enable"' in off and "disabled" not in off


def test_스크립트가_없으면_판의_내용을_편다(world):
    html = repos_page.render_page("tok")
    css = re.search(r"<noscript><style>(.*?)</style></noscript>", html[html.index('<div class="rs"'):]).group(1)
    assert ".rs .rs-r .rp-info{display:block!important" in css


def test_여는_길은_쓰지_않고_git_을_안_부른다(world, monkeypatch):
    def boom(*a, **kw):
        raise AssertionError(f"프로세스를 띄웠다: {a}")
    monkeypatch.setattr(subprocess, "Popen", boom)
    real, seen = repo_state.collect, []

    def spy(conn, **kw):
        seen.append(conn.execute("PRAGMA query_only").fetchone()[0])
        return real(conn, **kw)
    monkeypatch.setattr(repo_state, "collect", spy)
    assert "2곳" in repos_page.render_page("tok") and seen == [1]


def test_머지를_고치는_세션은_열_때_등록부에서_읽는다(world, monkeypatch):
    iid = tracker.create(world, "이슈", size="M")
    rid = world.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                        " VALUES(?,'aa','b','main','초록','failed','',?,?)", (iid, AT, AT)).lastrowid
    world.commit()
    tracker.setting_set(world, merge_worker.halt_key("aa"), f"{AT} · 큐 {rid} 게이트 red")
    tracker.setting_set(world, merge_worker.halt_meta_key("aa"),
                        json.dumps({"issue": iid, "row": rid, "branch": "b", "reds": 1}))
    sid = "abcd1234-1111-4222-8333-444444444444"
    tracker.add_session(world, iid, f"merge-{rid}-b", "", sid[:8], origin="repair")
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    write_session(sessguard.root(), sid, status="busy")
    b = body(repos_page.render_page("tok"))
    assert "세션이 고치고 있다" in b and "사람이 봐야" not in b
    write_session(sessguard.root(), sid, status="waiting")
    b = body(repos_page.render_page("tok"))
    assert "세션이 고치고 있다" not in b and "고치던 세션이 답을 기다린다" in b


def test_읽기_실패는_없음과_다르게_말한다(world, monkeypatch, capsys):
    def boom(*a, **kw):
        raise RuntimeError("database is <locked>")
    monkeypatch.setattr(repo_state, "collect", boom)
    with LiveConsole() as c:
        st, html = c.get("/repos")
    b = body(html)
    assert st == 200 and "저장소를 읽지 못했다" in b and "database is &lt;locked&gt;" in b
    assert '<a class="rs-btn" href="/repos">' in b and "다시 읽기" in b and "등록된 저장소가 없다" not in b
    assert "[repos]" in capsys.readouterr().err


def test_사외_접두에서_링크가_접두를_단다(world):
    iid = tracker.create(world, "이슈", size="S")
    tracker.update(world, iid, tags="repo:aa")
    config.set_request_base("/wd/c/abc")
    try:
        b = body(repos_page.render_page("tok"))
    finally:
        config.set_request_base(None)
    assert 'action="/wd/c/abc/repos/check"' in b and 'href="/wd/c/abc/issues?view=list&amp;tag=repo:aa"' in b
    assert 'href="/wd/c/abc/merge#lane-aa"' in b and 'href="/wd/c/abc/code/aa"' in b
    assert [u for u in re.findall(r'(?:href|action)="(/[^"]*)"', b) if not u.startswith("/wd/c/abc/")] == []


# ── 새 이슈로 맡기기(판 4, 결정 31·36·38) ─────────────────────────────

def test_손볼_것의_할_일_단추():
    j = judged("a-b", can_launch=False, fixes=[fix("bad", cmd="cd x", todo=todo("trust", True)), fix(todo=todo("decl")), fix()])
    html = info(repos_page.row_html(j, "t", now=NOW))
    # 누름은 창 틀이 받아 쪽을 옮기지 않고 채운 창을 연다(#20485 판 2) — 주소는 JS 없는 길
    assert '<a class="rs-btn" href="/repos?new=a-b&amp;for=trust#new" data-wd-new data-ni-q="new=a-b&amp;for=trust">PC 에서 할 일로 담기</a>' in html
    assert '<a class="rs-btn" href="/repos?new=a-b&amp;for=decl#new" data-wd-new data-ni-q="new=a-b&amp;for=decl">세션에 맡기기</a>' in html
    assert html.count("#new") == 2 and "새 이슈 맡기기" not in html
    fine = info(repos_page.row_html(judged("a-b", open_issues=0), "t", now=NOW))
    assert '<a class="rs-go" href="/repos?new=a-b#new" data-wd-new data-ni-q="new=a-b"><b>이 저장소에 새 이슈 맡기기</b>' in fine


def new_sheet(html):
    m = re.search(r'<form id="new".*?</form><a class="ni-scrim"[^>]*>', html, re.S)
    return m and m.group(0)


def test_쿼리일_때만_새_이슈_판과_스크립트가_선다(world):
    with LiveConsole() as c:
        plain, got = c.get("/repos")[1], c.get("/repos?new=aa")[1]
    assert new_sheet(plain) is None and ui.NEWISSUE_HOOK_JS not in plain
    assert new_sheet(got) and ui.NEWISSUE_HOOK_JS in got and ui.NEWISSUE_JS not in got      # 쪽에는 갈고리만(#20485 판 2)
    assert plain.count(ui.REPOPICK_CSS) == got.count(ui.REPOPICK_CSS) == 1      # 프로젝트 기본을 고르는 걸음도 쓴다
    assert 'name="back" value="/repos"' in new_sheet(got)


@pytest.mark.parametrize("q", [
    {"new": ["zz"]}, {"new": ["bb"]}, {"new": ["aa"], "for": ["trust"]}, {"new": ["aa"], "for": ["<i>"]}, {"for": ["trust"]},
    {"new": ["zz"], "for": ["manifest"]}, {"new": ["aa"], "for": ["manifest"]}, {"new": ["<script>x"]}, {}])
def test_모르는_키와_이름이나_풀린_손볼_것이면_판_없이_선다(world, q):
    """`bb` 는 폴더가 없어 새 이슈를 못 맡긴다. `aa` 에는 손볼 것이 없다."""
    html = repos_page.render_page("tok", q)
    assert new_sheet(html) is None and "2곳" in html and "<script>x" not in html


def test_채운_글은_지금_판정에서_온다(world, tmp_path):
    q = {"new": ["aa"], "for": ["trust"]}
    (tmp_path / ".claude.json").write_text("{}")
    f = new_sheet(repos_page.render_page("tok", q))
    assert "aa&lt;i&gt; 폴더 신뢰하기\nPC 에서 한 번 실행하고 신뢰를 고른다.\n\ncd ~/aa &amp;&amp; claude</textarea>" in f and "<i>" not in f
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {str(tmp_path / "aa"): {"hasTrustDialogAccepted": True}}}))
    assert new_sheet(repos_page.render_page("tok", q)) is None


def test_담은_뒤의_알림은_숫자만_받는다(world):
    def toast(v):
        return re.findall(r'<div class="toast">.*?</div>', repos_page.render_page("tok", {"added": [v]}))
    assert toast("12") == ['<div class="toast"><a href="/issues/12?back=/repos">#12 담김 — 보기</a></div>']
    assert [toast(v) for v in ("", "x", "1<b>", "-1", "9" * 40)] == [[]] * 5
    assert "keys=['added']" in ui.TOAST_URL_JS                             # 새로 고침에 다시 안 서게 하는 것은 셸이다


def test_판을_여는_길도_쓰지_않고_git_을_안_부른다(world, tmp_path, monkeypatch):
    (tmp_path / ".claude.json").write_text("{}")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("명령을 불렀다"))
    repos_page.render_page("tok")
    was = world.execute("PRAGMA data_version").fetchone()[0]
    for q in ({"new": ["aa"], "for": ["trust"]}, {"for": ["manifest"]}, {"new": ["aa"], "added": ["3"]}):
        repos_page.render_page("tok", q)
    assert new_sheet(repos_page.render_page("tok", {"for": ["manifest"]}))
    assert world.execute("PRAGMA data_version").fetchone()[0] == was


def test_판도_사외_접두를_단다(world):
    config.set_request_base("/wd/c/abc")
    try:
        html = repos_page.render_page("tok", {"new": ["aa"], "added": ["3"]})
    finally:
        config.set_request_base(None)
    f = new_sheet(html)
    assert 'action="/wd/c/abc/issues/new"' in f and f.count('href="/wd/c/abc/repos#repo-aa"') == 2
    assert 'href="/wd/c/abc/repos?new=aa#new"' in html and 'href="/wd/c/abc/issues/3?back=/repos"' in html
    assert [u for u in re.findall(r'(?:href|action|data-ni-home)="(/[^"]*)"', f) if not u.startswith("/wd/c/abc/")] == []


def test_메뉴_자리와_단축키와_아이콘(world):
    items = [p for p, _l, _i in ui.SUBNAV["/infra"]]
    assert items.index("/repos") < items.index("/settings")   # 사이에 플러그인 메뉴(Git 작업대, 이슈 #20182)가 낄 수 있다
    assert ui.GROUP["/repos"] == "/infra" and ui.HOTKEY_DEFAULTS["/repos"] == "6"
    assert 'class="chip on" href="/repos" aria-current="page"' in repos_page.render_page("tok")
    icons = {i for p, _l, i in ui.SUBNAV["/infra"] if p == "/repos"} | {i for i, _c in repos_page.STATE.values()} | {
        i for i, _c in repos_page.FACT.values()}
    assert icons <= icon_scan.manifest_names()
    assert icons <= set(icon_scan.scan_sources())       # 글꼴을 다시 지어도 안 떨어진다


def test_스타일은_토큰과_정한_크기만_쓴다():
    css = re.sub(r"/\*.*?\*/", "", ui.REPOS_CSS, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert set(re.findall(r"font-size:(\d+)px", css)) <= {"12", "14", "16", "20"}
    assert set(re.findall(r"font-weight:(\d+)", css)) <= {"400", "600"}
