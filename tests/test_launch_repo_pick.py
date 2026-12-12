"""「안 정함」 이슈의 띄우기 판 — 라디오 다섯(이슈 #20179 판 5 작업 4, r1 판단 23).

머리 줄 아래 칸(`next_view._where`)과 「옵션 바꿔 띄우기」 접이(`issues.launch_fold`)가 저장소 라디오를 싣고, 보는 저장소(잠시 보기 포함)로 미리 고르며,
「전체」·「안 정함」이면 비워 두어 단추가 「저장소를 고르면 띄운다」로 잠긴다(풀기는 `web/repopick.js`). 서버는 띄우기 폼의 `repo` 칸을 받아 「안 정함」
이슈면 발사 전에 `repos.pick(…, where="띄우기에서 골랐다")` 로 꼬리표를 붙인다. 이미 정해진 이슈의 칸은 무시한다."""
import json
import re

import pytest

import config
import dispatch
import issues
import next_view
import preflight
import repos
import sessguard
import sessionlist
import sitecfg
import tracker
import ui
from test_repo_pick import issue, queued, w  # noqa: F401 — 저장소 다섯을 세우는 fixture


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    yield
    ui.clear_scope()


def form(**kw):
    return {"token": ["T"], **{k: [v] for k, v in kw.items()}}


def detail(iid):
    code, html = issues.render_issue_detail("T", iid, agents={})
    assert code == 200
    return html


def part(html, name):
    m = re.search(rf'<(\w+)[^>]*data-rk-part="{name}"[^>]*>', html)
    assert m, name
    depth = 0
    for t in re.finditer(rf"<(/?){m.group(1)}\b", html[m.start():]):
        depth += -1 if t.group(1) else 1
        if not depth:
            return html[m.start():m.start() + t.end() + 1]


def where(html):
    line = part(html, "line")
    return line[line.index('<div class="rk-where">'):]


def fold(html):
    return re.search(r'<details class="lfold">.*?</details>', html, re.S).group(0)


def radios(html):
    """`[(값, 고름, 잠김)]` — 이름이 `repo` 인 라디오만."""
    return [(m.group(1), " checked" in m.group(2), " disabled" in m.group(2))
            for m in re.finditer(r'<input type="radio" name="repo" value="([^"]*)"([^>]*)>', html)]


def scope(word, peek=None):
    ui.set_scope(word, peek)


LOCKED = "저장소를 고르면 띄운다"
SIX = ["aa", "bb", "off", "nt", "aa-fork", "none"]           # 저장소 다섯 + 「저장소 없음」(꺼진 것·신뢰 없는 것은 잠긴다)


# ── 라디오와 미리 고르기 ──────────────────────────────────────────────

def test_전체_범위면_머리_줄과_접이에_라디오만_서고_고른_것이_없어_단추가_잠긴다(w):
    html = detail(issue(w))
    for area in (where(html), fold(html)):
        got = radios(area)
        assert [k for k, _, _ in got] == SIX and not any(on for _, on, _ in got)
        assert dict((k, off) for k, _, off in got) == {"aa": False, "bb": False, "off": True, "nt": True, "aa-fork": False, "none": False}
    for area in (part(html, "line"), fold(html)):
        b = re.search(r"<button[^>]*data-pick-lock[^>]*>.*?</button>", area, re.S).group(0)
        assert " disabled" in b and LOCKED in b and "rk-lock" in b


@pytest.mark.parametrize("word,on", [("bb", "bb"), (repos.NO_REPO, "none"), ("", ""), (None, "")])
def test_보이는_범위가_저장소나_없음이면_그_줄을_미리_고르고_안_정함이나_전체면_비운다(w, word, on):
    scope(word)
    html = detail(issue(w))
    for area in (where(html), fold(html)):
        assert [k for k, c, _ in radios(area) if c] == ([on] if on else [])
    locked = "data-pick-lock" in part(html, "line")
    assert locked is (not on)


def test_미리_고르면_단추는_열려_있고_잠금_글이_없다(w):
    scope("bb")
    html = detail(issue(w))
    assert "data-pick-lock" not in part(html, "line") + fold(html) and LOCKED not in part(html, "line") + fold(html)
    for area in (part(html, "line"), fold(html)):
        assert " disabled" not in re.search(r"<button type=\"submit\"[^>]*>", area).group(0)


def test_잠시_보기가_기억한_범위를_이긴다(w):
    scope("aa", "bb")
    assert [k for k, c, _ in radios(where(detail(issue(w)))) if c] == ["bb"]
    scope("aa", "*")                                    # 잠시 전체
    assert not [k for k, c, _ in radios(where(detail(issue(w)))) if c]


@pytest.mark.parametrize("word", ["off", "nt", "ghost"])
def test_못_띄우거나_모르는_저장소는_미리_고르지_않는다(w, word):
    scope(word)
    html = detail(issue(w))
    assert not [k for k, c, _ in radios(where(html) + fold(html)) if c] and "data-pick-lock" in part(html, "line")


def test_라디오는_머리_줄_폼에_form_속성으로_달고_접이는_폼_안에_있다(w):
    html = detail(issue(w))
    head = re.search(r'<form class="nw-f"[^>]* id="([^"]+)"', part(html, "line")).group(1)
    assert all(f' form="{head}"' in m for m in re.findall(r'<input type="radio" name="repo"[^>]*>', where(html)))
    assert ' form="' not in "".join(re.findall(r'<input type="radio" name="repo"[^>]*>', fold(html)))
    assert fold(html).index('<input type="radio" name="repo"') > fold(html).index('<form class="lform"')


def test_제안은_줄_표지와_말로만_보이고_고르지_않는다(w, monkeypatch, tmp_path):
    p = tmp_path / "site.toml"
    p.write_text('[repo_suggest.bb]\ntags = ["bug"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    try:
        html = detail(issue(w, "bug"))
        area = where(html)
        assert area.count('class="rk-chip">제안</span>') == 1 and "제안 관제소 — 꼬리표 bug" in area
        assert not [1 for _, c, _ in radios(area) if c]
        assert "bb" in [k for k, _, _ in radios(area)] and re.search(r'value="bb"[^>]*>(?:(?!<input).)*?rk-chip">제안', area, re.S)
    finally:
        sitecfg.reset_for_tests()


def test_정해진_이슈는_라디오가_없고_옛_줄_그대로다(w):
    scope("bb")
    iid = issue(w, "repo:aa")
    html = detail(iid)
    assert 'class="rk-lpick"' not in html and not radios(html) and not re.search(r"<button[^>]*data-pick-lock", html)
    assert "Alpha" in where(html) and "폴더에서 뜬다" in where(html)


def test_머리_줄_조각도_같은_라디오를_싣는다(w):
    scope("bb")
    iid = issue(w)
    code, frag = next_view.render_line_fragment("T", iid)
    assert code == 200 and [k for k, c, _ in radios(frag) if c] == ["bb"] and [k for k, _, _ in radios(frag)] == SIX


def test_산_세션이_있어도_안_정함이면_머리_줄에_라디오가_선다(w, tmp_path):
    iid = issue(w)
    sid = "aaaaaaaa-1111-4222-8333-944455556666"
    tracker.add_session(w, iid, "s", sid, sid[:8])
    from helpers import write_session
    write_session(sessguard.root(), sid, status="idle", cwd=str(tmp_path / "aa"))
    html = detail(iid)
    assert [k for k, _, _ in radios(where(html))] == SIX and "data-pick-lock" in part(html, "line")


def test_안_정함이어도_띄우기가_안_서는_줄이면_옛_줄이다(w):
    iid = issue(w)
    tracker.update(w, iid, state="done")
    html = detail(iid)
    assert not radios(part(html, "line")) and 'class="rk-lpick"' not in part(html, "line")


def test_계보_카드의_띄우기_자리는_안_정함이면_없다(w, monkeypatch):
    monkeypatch.setattr(next_view, "_chain_turn", lambda conn, row, rows: {
        "kind": "broken", "broken": {"code": "B9", "at": ""}, "word": "끊김", "short": ""})
    scope("bb")
    assert next_view.render_chainact(w, issue(w), token="T") == ""


def test_머지_요청이_줄에_선_안_정함_이슈는_모든_줄이_잠겨_미리_고르지_않는다(w):
    scope("bb")
    iid = issue(w)
    queued(w, iid)
    html = detail(iid)
    got = radios(where(html))
    assert got and all(off for _, _, off in got) and not any(on for _, on, _ in got) and "data-pick-lock" in part(html, "line")


# ── 서버 ──────────────────────────────────────────────────────────────

@pytest.fixture
def runs(w, monkeypatch, tmp_path):
    """발사 대역 — 부를 때의 cwd 와 그때 이슈 꼬리표를 적는다. 중립 작업 폴더는 임시 자리다."""
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(p): {"hasTrustDialogAccepted": True} for p in (tmp_path / "aa", tmp_path / "bb", tmp_path / "neutral")}}), encoding="utf-8")
    seen = []

    def fake(prompt, seq, **kw):
        seen.append({"cwd": kw.get("cwd"), "tags": tracker.get(w, kw["issue_id"])["tags"]})
        return ("n", 0, "backgrounded · abcd1234")
    monkeypatch.setattr(dispatch, "run_claude", fake)
    return seen


def logs(conn, iid, head):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(head)]


@pytest.mark.parametrize("quick", ["1", ""])
def test_고르고_띄우면_발사_전에_꼬리표를_붙이고_그_저장소_폴더에서_뜬다(w, runs, tmp_path, quick):
    iid = issue(w, "x")
    code, html, loc = issues.handle_session_launch(iid, form(repo="bb", quick=quick))
    assert code == 200 and loc.startswith(f"/issues/{iid}")
    assert runs == [{"cwd": str(tmp_path / "bb"), "tags": "x,repo:bb"}]            # 꼬리표가 먼저, 그 뒤 발사
    assert logs(w, iid, "[저장소]") == ["[저장소] 안 정함 → 관제소 — 띄우기에서 골랐다"]
    assert tracker.get(w, iid)["state"] == "doing"


def test_저장소_없음도_끝까지_받는다(w, runs, tmp_path):
    iid = issue(w)
    code, _html, _loc = issues.handle_session_launch(iid, form(repo="none", quick="1"))
    assert code == 200 and runs == [{"cwd": str(tmp_path / "neutral"), "tags": "repo:none"}]
    assert logs(w, iid, "[저장소]") == ["[저장소] 안 정함 → 저장소 없음 — 띄우기에서 골랐다"]


@pytest.mark.parametrize("tag", ["repo:aa", "repo:none"])
def test_이미_정해진_이슈의_칸은_무시한다(w, runs, tmp_path, tag):
    iid = issue(w, tag)
    code, _html, _loc = issues.handle_session_launch(iid, form(repo="bb", quick="1"))
    assert code == 200 and runs[0]["tags"] == tag and tracker.get(w, iid)["tags"] == tag
    assert not logs(w, iid, "[저장소]")


def test_프로젝트_기본으로_풀리는_이슈의_칸도_무시한다(w, runs, tmp_path):
    iid = issue(w, "x")
    tracker.project_create(w, "pj", "프로젝트")
    repos.set_default(w, "pj", "aa")
    assert tracker.set_issue_projects(w, iid, [tracker.project_get(w, "pj")["id"]])
    issues.handle_session_launch(iid, form(repo="bb", quick="1"))
    assert runs == [{"cwd": str(tmp_path / "aa"), "tags": "x"}] and not logs(w, iid, "[저장소]")


def test_칸이_없거나_비면_옛_거절_그대로다(w, runs):
    iid = issue(w)
    for f in (form(quick="1"), form(repo="", quick="1")):
        code, html, loc = issues.handle_session_launch(iid, f)
        assert (code, html) == (409, "") and loc.endswith("#launch")
    assert runs == [] and tracker.get(w, iid)["tags"] == "" and not logs(w, iid, "[저장소]")
    assert [t for t in logs(w, iid, "[띄우기 실패]")]


@pytest.mark.parametrize("key,why", [("nt", "폴더 신뢰가 없다"), ("off", "꺼져"), ("ghost", "모르는 저장소다")])
def test_못_고르는_저장소면_아무것도_안_쓰고_안_띄운다_빠른_길(w, runs, key, why):
    iid = issue(w)
    code, html, loc = issues.handle_session_launch(iid, form(repo=key, quick="1"))
    assert (code, html) == (409, "") and loc == f"/issues/{iid}#launch"
    assert runs == [] and tracker.get(w, iid)["tags"] == "" and not logs(w, iid, "[저장소]")
    fail = logs(w, iid, "[띄우기 실패]")
    assert len(fail) == 1 and why in fail[0] and "세션을 띄우지 않았다" in fail[0]


def test_못_고르는_저장소면_접이_길은_거절_화면이다(w, runs):
    iid = issue(w)
    code, html, loc = issues.handle_session_launch(iid, form(repo="nt"))
    assert code == 409 and loc == "" and "폴더 신뢰가 없다" in html and "세션을 띄우지 않았다" in html
    assert runs == [] and tracker.get(w, iid)["tags"] == ""


def test_머지_요청이_줄에_선_이슈는_고르지_못하고_안_띄운다(w, runs):
    iid = issue(w)
    queued(w, iid)
    code, html, loc = issues.handle_session_launch(iid, form(repo="bb", quick="1"))
    assert code == 409 and runs == [] and tracker.get(w, iid)["tags"] == ""
    assert "머지 요청이 줄에 서 있다" in logs(w, iid, "[띄우기 실패]")[0]


def test_조정_이슈의_칸은_보지_않는다(w, monkeypatch):
    import coord
    iid = issue(w, "조정")
    monkeypatch.setattr(coord, "call", lambda conn, i, **kw: (True, "ok"))
    issues.handle_session_launch(iid, form(repo="bb"))
    assert tracker.get(w, iid)["tags"] == "조정"


def test_세션을_못_띄워도_고른_저장소는_남는다_다시_띄울_때_안_물어본다(w, monkeypatch, tmp_path):
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: ("n", 1, "ssh 끊김"))
    iid = issue(w)
    code, _h, _l = issues.handle_session_launch(iid, form(repo="bb", quick="1"))
    assert code == 502 and tracker.get(w, iid)["tags"] == "repo:bb"


@pytest.mark.parametrize("quick", ["1", ""])
def test_고른_저장소는_산_세션_가드와_사전_점검보다_먼저_붙는다(w, runs, monkeypatch, quick):
    """꼬리표 쓰기는 가드·사전 점검 **앞**이다(이슈 #20332) — 가드가 거절하거나 사전 점검이 확인 화면을 내도 고른 저장소는 남아, 다시 띄울 때
    또 묻지 않는다. 순서가 뒤집히면 이 두 갈래에서 꼬리표가 빈다."""
    iid = issue(w)
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: sessguard.Verdict(False, "산 세션이 있다"))
    code, _h, _l = issues.handle_session_launch(iid, form(repo="bb", quick=quick))
    assert code == 409 and runs == [] and tracker.get(w, iid)["tags"] == "repo:bb"
    assert logs(w, iid, "[저장소]") == ["[저장소] 안 정함 → 관제소 — 띄우기에서 골랐다"]
    iid2 = issue(w)
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: sessguard.Verdict(True))
    monkeypatch.setattr(preflight, "check_body", lambda b: ([{"label": "http://x", "ok": False, "detail": "죽었다"}], "1건 실패"))
    code, _h, _l = issues.handle_session_launch(iid2, form(repo="bb", quick=quick))
    assert runs == [] and tracker.get(w, iid2)["tags"] == "repo:bb"


def test_새_이슈_판의_json_길도_칸을_받는다(w, runs, tmp_path):
    iid = issue(w)
    code, out = issues.handle_session_json(iid, form(repo="bb"))
    assert code == 200 and out["launched"] is True and runs == [{"cwd": str(tmp_path / "bb"), "tags": "repo:bb"}]


def test_json_길의_거절은_까닭을_말한다(w, runs):
    iid = issue(w)
    code, out = issues.handle_session_json(iid, form(repo="nt"))
    assert code == 409 and out["launched"] is False and "폴더 신뢰가 없다" in out["why"] and runs == []
    assert tracker.get(w, iid)["tags"] == ""
