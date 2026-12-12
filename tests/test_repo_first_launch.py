"""처음 띄우는 자리의 저장소(이슈 #20028 판 2 작업 4) — 인박스 「띄우기」와 맡길 거리의 맡기기·묶어 맡기기. 글과 규칙은
`specs/2026-12-07-repos-screen-mockups/pan2/decisions.md` 의 결정 76~80 과 3.3절이다."""
import json
import re
import shutil
import subprocess

import pytest

import delegate_model as dm
import delegate_view as dv
import dispatch
import inbox
import issues
import preflight
import repo_state
import repos
import sessionlist
import team_fixture
import teampromote
import tracker
import ui
from helpers import LiveConsole
from test_repo_pick import TOKEN, in_project, picked_logs, tags, w  # noqa: F401 — `w` 는 저장소 다섯을 세우는 픽스처


@pytest.fixture
def ran(w, monkeypatch):  # noqa: F811
    """발사 대역 — 띄운 것마다 `(폴더 이름, 발사문)`."""
    out = []

    def run(prompt, seq, *a, **kw):
        out.append((kw["cwd"].rsplit("/", 1)[-1], prompt))
        return "nm", 0, "backgrounded · def45678"
    monkeypatch.setattr(dispatch, "run_claude", run)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_resolve_sid", lambda bg: f"sid-{bg}")
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    return out


@pytest.fixture
def judged_n(monkeypatch):
    """판정을 잰 횟수 — 쪽마다 한 번이다."""
    n, real = [], repo_state.judge_all
    monkeypatch.setattr(repo_state, "judge_all", lambda conn, *a, **k: n.append(1) or real(conn, *a, **k))
    return n


def text(html):
    """태그와 아이콘을 벗긴 글."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", re.sub(r'<span class="msr[^>]*>.*?</span>', "", html))).strip()


def count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


# ── 인박스 ────────────────────────────────────────────────────────────

def idea(conn, tags="", title="조각 일"):
    return tracker.create(conn, title, kind="idea", tags=tags)


def launch_form(iid):
    return re.search(rf'<form action="/inbox/{iid}/launch".*?</form>', inbox.render_detail("T", iid), re.S).group(0)


def line_of(form):
    return re.search(r"<summary.*?</summary>", form, re.S).group(0)


def go_button(form):
    return re.search(r'<button type="submit" class="btn wide"[^>]*>', form).group(0)


def test_인박스는_어느_폴더에서_뜨는지_말하고_거기서_바꾼다(w, judged_n):  # noqa: F811
    iid = idea(w, "repo:bb")
    f = launch_form(iid)
    assert text(line_of(f)) == "관제소 폴더에서 뜬다 · ~/bb바꾸기접기"
    assert not re.search(r"<details[^>]* open", f) and "disabled" not in go_button(f) and len(judged_n) == 1
    assert re.findall(r'name="repo" value="([^"]*)"( checked)?( disabled)?', f) == [
        ("aa", "", ""), ("bb", " checked", ""), ("off", "", " disabled"), ("nt", "", " disabled"), ("aa-fork", "", ""),
        ("none", "", "")]                                                  # 「저장소 없음」 줄(이슈 #20179 판 5)


def test_안_고른_조각은_안_고름이_앞에_서고_목록에_고른_것이_없다(w):  # noqa: F811
    f = launch_form(idea(w))                                       # 꼬리표 없으면 「안 정함」 — 전체 기본(aa)이 아니다(#20179 판 2)
    assert text(line_of(f)).startswith("안 정함 · 세션을 띄우기 전에 저장소를 고른다") and "세션 못 띄움 · 저장소를 안 정했다" in text(line_of(f))
    assert " checked" not in "".join(re.findall(r'<input type="radio"[^>]*>', f))


def test_못_띄우는_저장소면_띄우기만_잠기고_바꾸기는_열려_있다(w):  # noqa: F811
    iid = idea(w, "repo:nt")
    f = launch_form(iid)
    assert "정해져 있다 · ~/nt" in text(line_of(f)) and "세션 못 띄움 · 폴더 신뢰가 없다" in text(line_of(f))
    assert "disabled" in go_button(f) and re.search(r"<details[^>]* open", f)
    # 스크립트가 없으면 잠긴 단추를 풀 길이 없다 — 고른 저장소로 보내는 단추가 따로 선다
    assert re.search(r'<noscript><button type="submit"[^>]*>고른 저장소에서 띄우기</button></noscript>', f)
    # 스크립트가 갈아 끼울 줄 — 띄울 수 있는 저장소마다 하나
    assert re.findall(r'<template data-ib-line="([^"]*)">', f) == ["aa", "bb", "aa-fork", "none"]
    h = inbox.render_detail("T", iid)
    assert f'action="/inbox/{iid}/promote"' in h and f'action="/inbox/{iid}/delete"' in h
    assert ui.REPOPICK_CSS in h and ui.INBOX_JS in h


def test_조각을_여는_길은_DB_에_쓰지_않는다(w, monkeypatch):  # noqa: F811
    iid, before = idea(w, "repo:bb"), w.execute("PRAGMA data_version").fetchone()[0]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("명령을 불렀다"))
    inbox.render_detail("T", iid)
    assert w.execute("PRAGMA data_version").fetchone()[0] == before


def test_고른_저장소는_띄우기와_함께_간다(w, ran):  # noqa: F811
    iid = idea(w, "관제소")
    code, _h, loc = inbox.handle_launch(iid, {"token": ["T"], "repo": ["bb"], "pf_force": ["1"]})
    assert loc == f"/issues/{iid}", code
    assert [c for c, _p in ran] == ["bb"] and tags(w, iid) == "관제소,repo:bb"
    assert picked_logs(w, iid) == ["[저장소] 안 정함 → 관제소 — 인박스에서 골랐다"]
    assert "[저장소]" not in ran[0][1]                                    # 덧붙인 생각이 아니다


def test_안_고르고_띄우면_값이_그대로다(w, ran):  # noqa: F811
    """안 정한 조각은 전체 기본에서 뜨지 않고 거절한다(#20179 판 2) — 값은 어느 쪽도 그대로다."""
    a, b = idea(w), idea(w, "repo:bb")
    assert inbox.handle_launch(a, {"token": ["T"], "pf_force": ["1"]})[2] == ""
    assert inbox.handle_launch(b, {"token": ["T"], "pf_force": ["1"]})[2] == f"/issues/{b}"
    assert [c for c, _p in ran] == ["bb"] and (tags(w, a) or "", tags(w, b)) == ("", "repo:bb")


def test_확인_화면을_거쳐도_고른_저장소에서_뜬다(w, ran):  # noqa: F811
    """발사 전 확인의 재제출은 정해진 칸만 되싣는다 — 고른 값은 조각에 남아 있어야 한다."""
    inbox.handle_new({"text": ["두 줄 조각\n본문"]})
    iid = tracker.list_ideas(w)[0]["id"]
    code, html, loc = inbox.handle_launch(iid, {"token": ["T"], "repo": ["bb"]})
    assert (code, loc) == (200, "") and "발사 전 확인" in html and ran == []
    assert inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"]})[2] == f"/issues/{iid}"
    assert [c for c, _p in ran] == ["bb"] and "[저장소]" not in ran[0][1]


@pytest.mark.parametrize("had,key,code,say", [
    ("repo:aa", "ghost", 400, "모르는 저장소다: ghost — 아무것도 만들지 않았다"),
    ("repo:aa", "nt", 409, "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 만들지 않았다"),
    ("repo:nt", "", 409, "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다. 아무것도 만들지 않았다"),
    ("repo:off", "off", 409, "꺼진것에서 세션을 못 띄운다 — 꺼져 있다. 아무것도 만들지 않았다")])
def test_못_띄우는_저장소는_조각을_쓰기_전에_거절한다(w, ran, had, key, code, say):  # noqa: F811
    iid = idea(w, had)
    got, html, loc = inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"], **({"repo": [key]} if key else {})})
    assert (got, loc) == (code, "") and say in text(html) and f'href="/inbox/{iid}"' in html
    assert tracker.get(w, iid)["kind"] == "idea" and tags(w, iid) == had and ran == [] and picked_logs(w, iid) == []


def test_머지_요청이_줄에_선_조각은_저장소를_바꾸지_않고_안_띄운다(w, ran):  # noqa: F811
    """다시 고르기의 서버 규칙(이슈 #20179 판 2 작업 3)이 인박스 띄우기에도 걸린다."""
    iid = idea(w, "repo:aa")
    w.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(?,'aa','wt','waiting','t','t')",
              (iid,))
    w.commit()
    got, html, loc = inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"], "repo": ["bb"]})
    assert (got, loc) == (409, "") and "머지 요청이 줄에 서 있다 — 머지되거나 빠진 뒤 바꾼다. 아무것도 만들지 않았다" in text(html)
    assert tracker.get(w, iid)["kind"] == "idea" and tags(w, iid) == "repo:aa" and ran == [] and picked_logs(w, iid) == []


def test_못_띄우는_조각도_이슈로만_올리기는_된다(w):  # noqa: F811
    iid = idea(w, "repo:nt")
    assert inbox.handle_promote(iid, {})[2] == f"/issues/{iid}"
    assert tracker.get(w, iid)["kind"] == "normal"


@pytest.fixture
def team(w, monkeypatch):  # noqa: F811
    """`bb` 가 팀 저장소인 합류한 콘솔(서버에는 못 닿아 옛 번호로 띄운다) — 팀으로 올린 번호를 적는다."""
    team_fixture.joined(w)
    team_fixture.FakeApi(monkeypatch)
    w.execute("UPDATE repo SET team=1 WHERE key='bb'")
    w.commit()
    up, real = [], teampromote.promote_now
    monkeypatch.setattr(teampromote, "promote_now", lambda c, i, *a, **k: up.append(i) or real(c, i, *a, **k))
    return up


def test_고른_저장소가_팀_이슈인지를_정한다(w, team, ran):  # noqa: F811
    a, b = idea(w), idea(w, "repo:bb")
    assert launch_form(a).count("팀 이슈로 만든다") == 1
    assert inbox.handle_launch(a, {"token": ["T"], "repo": ["bb"], "pf_force": ["1"]})[2]
    assert inbox.handle_launch(b, {"token": ["T"], "repo": ["aa"], "pf_force": ["1"]})[2]      # 팀 조각을 개인 저장소로
    assert team == [a] and [c for c, _p in ran] == ["bb", "aa"]


def test_팀_조각도_못_띄우면_이슈로_올리지_않는다(w, team, ran):  # noqa: F811
    iid = idea(w, "repo:bb")
    repos.bind(w, "bb", "local", "/없는/자리")
    assert inbox.handle_launch(iid, {"token": ["T"], "pf_force": ["1"]})[0] == 409
    assert team == [] and ran == [] and tracker.get(w, iid)["kind"] == "idea"


# ── 맡기기 ────────────────────────────────────────────────────────────

@pytest.fixture
def lc(ran):
    with LiveConsole() as c:
        yield c


def task(conn, title="맡길 일", tags="", **kw):
    return tracker.create(conn, title, tags=tags, **{"size": "S", **kw})


def row_of(html, iid, where):
    """그 이슈의 행 하나(`d` 데스크톱, `p` 폰) — 다음 행이나 목록 끝까지."""
    return re.split(r'data-key="dlg-|</section>', html.split(f'data-key="dlg-{where}-{iid}"', 1)[1], maxsplit=1)[0]


def test_맡기기_판이_폴더를_말하고_바꾸기는_없다(w, lc, judged_n):  # noqa: F811
    a, b = task(w, tags="repo:bb"), task(w)
    _c, h = lc.get("/delegate")
    assert len(judged_n) == 1 and ui.REPOPICK_CSS in h
    for where in "dp":
        info = row_of(h, a, where).split('class="rp-info"')[1]
        assert "관제소 폴더에서 뜬다 · ~/bb" in text(info) and "안 고름" not in info and "바꾸기" not in info
        assert "안 정함 · 세션을 띄우기 전에 저장소를 고른다세션 못 띄움 · 저장소를 안 정했다" in text(row_of(h, b, where))      # 「안 정함」(#20179 판 2)
        assert f'action="/delegate/give/{a}"' in row_of(h, a, where)


def test_못_띄우면_맡기기_대신_발사_준비_화면이다(w, lc):  # noqa: F811
    ready, big = task(w, tags="repo:nt"), task(w, tags="repo:nt", size="M")
    tidy = task(w, tags=f"repo:nt,{dm.TAG_HUMAN}")
    _c, h = lc.get("/delegate")
    assert "/delegate/give/" not in h.split("<script>")[0]
    for where in "dp":
        main = {i: text(row_of(h, i, where).split("data-rp-primary>")[1].split("</div>")[0]) for i in (ready, big, tidy)}
        assert main == {ready: "발사 준비 화면", big: "열기", tidy: "정리하러"}
        for iid in (ready, big):
            got = row_of(h, iid, where)
            assert got.count(f'href="/issues/{iid}?back=/delegate#launch"') == 1 and "세션 못 띄움 · 폴더 신뢰가 없다" in text(got)
        assert "rp-info" not in row_of(h, tidy, where) and "#launch" not in row_of(h, tidy, where)      # 맡기는 단추가 없는 행


def test_맡기기를_서버도_거절한다(w, lc, ran):  # noqa: F811
    iid = task(w, tags="repo:nt")
    code, loc, body = lc.post(f"/delegate/give/{iid}", {}, TOKEN)
    assert code == 409 and not loc and "맡기지 않았다" in body and "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다" in body
    assert f'href="/issues/{iid}?back=/delegate#launch"' in body and ran == [] and tracker.get(w, iid)["state"] == "open"


def test_고른_이슈는_그_폴더에서_뜬다(w, lc, ran):  # noqa: F811
    assert lc.post(f"/delegate/give/{task(w, tags='repo:bb')}", {}, TOKEN)[0] == 302
    assert [c for c, _p in ran] == ["bb"]


# ── 묶어 맡기기 ───────────────────────────────────────────────────────

def chunk(conn, *each):
    return [task(conn, f"머리 — {i}", t) for i, t in enumerate(each)]


def confirm(lc):
    return re.search(r'<form class="dlg-cf".*?</form>', lc.get(dv.bundle_href("머리"))[1], re.S).group(0)


def shown(form):
    """확인 줄에서 숨지 않은 저장소 칸의 글."""
    return [text("<i" + p) for p in re.split(r'<div class="rk-(?:card|note)', form.split('<div class="dlg-cfbtns">')[0])[1:]
            if " hidden" not in p.split(">")[0]]


def locked(form):
    return "disabled" in re.search(r'<button type="submit"[^>]*data-min[^>]*>', form).group(0)


def give(lc, ids):
    return lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)


def newest(conn):
    return conn.execute("SELECT MAX(id) FROM issue").fetchone()[0]


def in_bb_project(conn, ids):
    in_project(conn, ids[0], "bb")
    for i in ids[1:]:
        assert tracker.set_issue_projects(conn, i, [tracker.project_get(conn, "pj")["id"]])


def test_안_고른_것과_같은_저장소_태그는_갈린_것이다(w, lc, ran, judged_n):  # noqa: F811
    """안 고른 이슈는 「안 정함」이라 전체 기본(aa)과 한 저장소가 아니다(#20179 판 2)."""
    ids = chunk(w, "", "repo:aa", "")
    f = confirm(lc)
    assert len(judged_n) == 1 and locked(f) and shown(f) == [
        "저장소가 갈린다저장소를 안 정했다 2건 · Alpha 1건. 한 세션은 한 폴더에서 돈다. 한 저장소 것만 남기면 맡길 수 있다."]
    assert give(lc, ids)[0] == 409 and ran == []


def test_일부만_태그를_달아도_묶음은_그_저장소에서_뜬다(w, lc, ran):  # noqa: F811
    """둘은 프로젝트 기본으로, 하나는 태그로 같은 저장소다."""
    ids = chunk(w, "관제소", "관제소", "관제소,repo:bb")
    in_bb_project(w, ids[:2])
    assert shown(confirm(lc)) == ["관제소 폴더에서 뜬다 · ~/bb"] and give(lc, ids)[0] == 302
    assert [c for c, _p in ran] == ["bb"] and tags(w, newest(w)) == "관제소,repo:bb,묶음"


def test_모두_안_골랐으면_묶음도_안_고른_채다(w, lc, ran):  # noqa: F811
    ids = chunk(w, "", "", "")
    n = count(w)
    assert shown(confirm(lc)) == ["안 정함 · 세션을 띄우기 전에 저장소를 고른다세션 못 띄움 · 저장소를 안 정했다"] and give(lc, ids)[0] == 409   # 「안 정함」(#20179 판 2)
    assert ran == [] and count(w) == n


def test_모두_프로젝트_기본이어도_그_저장소에서_뜬다(w, lc, ran):  # noqa: F811
    """묶음 이슈는 그 프로젝트에 안 묶인다 — 태그가 없으면 원래 이슈들의 프로젝트 기본을 꼬리표로 단다."""
    ids = chunk(w, "", "", "")
    in_bb_project(w, ids)
    assert shown(confirm(lc)) == ["안 고름 · 관제소 폴더에서 뜬다 · ~/bb"] and give(lc, ids)[0] == 302
    assert [c for c, _p in ran] == ["bb"]


def test_묶음이_팀_이슈가_되면_맡기기_전에_말한다(w, team, lc, ran):  # noqa: F811
    """묶음 본문에 원래 이슈의 번호와 제목이 실려 팀 서버로 간다. 묶음에 저장소가 안 달리면 개인이다."""
    say = "팀 이슈로 만든다. 고른 이슈의 번호와 제목이 팀 서버로 간다."
    ids = chunk(w, "repo:aa", "repo:aa", "repo:aa")                        # 안 고른 것은 「안 정함」이라 갈린다(#20179 판 2)
    assert say not in confirm(lc)
    w.execute("UPDATE repo SET team=1 WHERE key='aa'")
    w.commit()
    f = confirm(lc)
    assert shown(f) == ["Alpha 폴더에서 뜬다 · ~/aa" + say] and f.count(say) == 1
    assert give(lc, ids)[0] == 302 and team == [newest(w)]


def test_프로젝트_기본이_팀_저장소인_묶음도_말한다(w, team, lc):  # noqa: F811
    in_bb_project(w, chunk(w, "", "", ""))
    assert shown(confirm(lc)) == ["안 고름 · 관제소 폴더에서 뜬다 · ~/bb팀 이슈로 만든다. 고른 이슈의 번호와 제목이 팀 서버로 간다."]


def test_저장소가_갈리면_잠그고_세어_보이고_서버도_거절한다(w, lc, ran):  # noqa: F811
    ids, say = chunk(w, "repo:bb", "repo:aa", "repo:aa"), "Alpha 2건 · 관제소 1건. 한 세션은 한 폴더에서 돈다. 한 저장소 것만 남기면 맡길 수 있다."
    f, n = confirm(lc), count(w)
    assert locked(f) and shown(f) == ["저장소가 갈린다" + say]
    assert re.findall(r'data-repo="([^"]*)" data-name="([^"]*)"( data-picked)?', f) == [
        ("bb", "관제소", " data-picked"), ("aa", "Alpha", " data-picked"), ("aa", "Alpha", " data-picked")]
    code, loc, body = give(lc, ids)
    assert code == 409 and not loc and "저장소가 갈린다" in body and say in body and count(w) == n and ran == []
    assert give(lc, ids[1:])[0] == 302 and [c for c, _p in ran] == ["aa"]          # 한 저장소 것만 남기면 뜬다


def test_못_띄우는_저장소의_묶음도_잠기고_서버도_거절한다(w, lc, ran):  # noqa: F811
    ids = chunk(w, "repo:nt", "repo:nt", "repo:nt")
    f, n = confirm(lc), count(w)
    assert locked(f) and len(shown(f)) == 1 and "세션 못 띄움 · 폴더 신뢰가 없다" in shown(f)[0]
    code, _l, body = give(lc, ids)
    assert code == 409 and "새것에서 세션을 못 띄운다 — 폴더 신뢰가 없다" in body and count(w) == n and ran == []


def test_다시_띄우기도_못_띄우면_팀으로_올리기_전에_까닭을_말한다(w, team, lc, ran):  # noqa: F811
    ids = chunk(w, "repo:bb", "repo:bb", "repo:bb")
    bid = dm.create_bundle_idea(w, "머리", [tracker.get(w, i) for i in ids])
    repos.bind(w, "bb", "local", "/없는/자리")
    code, _l, body = lc.post(f"/delegate/bundle/{bid}/launch", {}, TOKEN)
    assert code == 409 and "폴더가 없다" in body and f'action="/delegate/bundle/{bid}/launch"' in body
    assert team == [] and ran == [] and tracker.get(w, bid)["kind"] == "idea"


# ── web/delegate.js 의 셈 ─────────────────────────────────────────────

A, A0, B = ("aa", "Alpha", True), ("aa", "Alpha", False), ("bb", "관제소", True)


@pytest.mark.parametrize("items,want", [
    ((B, A, A0), {"n": 3, "split": "Alpha 2건 · 관제소 1건", "key": None, "none": False}),
    ((B, A), {"n": 2, "split": "관제소 1건 · Alpha 1건", "key": None, "none": False}),
    ((A, A0), {"n": 2, "split": "", "key": "aa", "none": False}),
    ((A0, A0), {"n": 2, "split": "", "key": "aa", "none": True}),
    ((), {"n": 0, "split": "", "key": None, "none": True})])
def test_체크한_것만_세어_정한다(items, want):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — delegate.js 동작 검사를 건너뛴다")
    rows = json.dumps([{"key": k, "name": n, "picked": p} for k, n, p in items])
    js = ("var document={addEventListener:function(){},querySelectorAll:function(){return []}},window={addEventListener:function(){}};"
          + str(ui.DELEGATE_JS) + f"\nconsole.log(JSON.stringify(window.esqBundle.plan({rows})));")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout.strip().splitlines()[-1]) == want
