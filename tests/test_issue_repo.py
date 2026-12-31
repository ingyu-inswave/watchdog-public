"""이슈 상세의 저장소(이슈 #20028 판 2 작업 2) — 시트·설정 칸·띄우기 줄·산 세션의 폴더, 못 띄우는 저장소의 잠금, 멈추고 띄우는 길이 세션을
멈추기 전에 저장소를 보는 것, 다른 화면이 실어 보낸 바꾼 알림(`repoed=`). 저장소 다섯은 `tests/test_repo_pick.py` 의 것이다."""
import re

import pytest

import dispatch
import issues
import next_view
import preflight
import repo_pick
import repo_state
import repos
import sessguard
import sessionlist
import tracker
import ui
from helpers import LiveConsole, write_session
from test_repo_pick import issue, queued, titled, w  # noqa: F401 — 저장소 다섯을 세우는 fixture

SID = "aaaaaaaa-1111-4222-8333-944455556666"
BG = SID[:8]


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))      # 머리 줄이 「확인 중」에 안 멈추게


def live(conn, iid, cwd="", status="idle"):
    tracker.add_session(conn, iid, "s", SID, BG)
    write_session(sessguard.root(), SID, status=status, cwd=str(cwd))


def form(**kw):
    return {"token": ["T"], **{k: [v] for k, v in kw.items()}}


@pytest.fixture
def untouched(monkeypatch):
    """멈추지도 띄우지도 않아야 한다."""
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("못 띄우는 저장소인데 세션을 멈췄다"))
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: pytest.fail("띄우지 않아야 한다"))


# ── 멈추기 전에 저장소를 본다 ─────────────────────────────────────────

@pytest.mark.parametrize("tag", ["repo:off", "repo:nt", "repo:ghost"])
def test_머리_줄의_멈추고_띄우기는_멈추기_전에_거절한다(w, untouched, tag):
    iid = issue(w, tag)
    live(w, iid)
    code, html, loc = issues.handle_session_launch(iid, form(quick="1", stop_first="1"))
    assert (code, html, loc) == (409, "", f"/issues/{iid}#launch")
    assert [r["text"] for r in tracker.logs(w, iid) if r["text"].startswith("[띄우기 실패] 띄울 자리가 없다")]


def test_거절_화면의_멈추고_띄우기도_멈추기_전에_거절한다(w, untouched):
    iid = issue(w, "repo:nt")
    live(w, iid)
    code, html, loc = issues.handle_session_launch(iid, form(stop_first="1", pf_force="1"))
    assert code == 409 and loc == "" and "폴더 신뢰가 없다" in html


def test_자동_발사도_쉬는_세션을_멈추기_전에_거절한다(w, untouched):
    iid = issue(w, "repo:nt")
    live(w, iid)
    line = issues._auto_launch(w, iid, {}, "결정 재개")
    assert line.startswith("launch-blocked: 저장소 nt 의 폴더 신뢰가 없다")


# ── 다른 화면이 바꾸고 보낸 알림 ──────────────────────────────────────

def note(conn, iid, prev, kind):
    return repo_pick.moved_note(conn, iid, prev, kind, "T")


def test_바꾸고_연_알림은_앞_값으로_되돌린다(w):
    iid = issue(w, "repo:aa")
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_FIELD)
    assert note(w, iid, "aa", "open") == (
        f'<div hidden data-rk-moved="#{iid} 저장소를 관제소로 바꿨다. 새로 띄우는 세션부터다" data-undo="aa" data-was="bb" data-token="T"'
        f' data-action="/issues/{iid}/repo"></div>')
    other = issue(w)
    repos.pick(w, other, "bb", where=repo_pick.WHERE_FIELD)
    assert ' data-undo=""' in note(w, other, "", "open")


def test_바꾸고_띄운_알림은_그_뒤에_뜬_세션이_있을_때만(w):
    iid = issue(w, "repo:aa")
    tracker.add_session(w, iid, "s", "", "a0000001")
    w.execute("UPDATE issue_session SET created='2026-01-01T00:00:00'")
    w.commit()
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_FIELD)
    assert note(w, iid, "aa", "launched") == ""
    tracker.add_session(w, iid, "s", "", "a0000002")
    assert note(w, iid, "aa", "launched") == f'<div hidden data-rk-moved="#{iid} 저장소를 관제소로 바꾸고 세션을 띄웠다"></div>'


@pytest.mark.parametrize("prev,kind", [
    ("", "open"), ("aa-fork", "open"), ("ghost", "open"), ("aa", "x"), ("aa", ""), ('"><script>', "open"), ("bb", "open")])
def test_지어낸_주소는_아무_말도_안_한다(w, prev, kind):
    iid = issue(w, "repo:aa")
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_FIELD)
    assert note(w, iid, prev, kind) == ""


def test_낡은_주소는_아무_말도_안_한다(w):
    iid = issue(w, "repo:aa")
    assert note(w, iid, "aa", "open") == ""
    repos.pick(w, iid, "bb", where=repo_pick.WHERE_FIELD)
    tracker.update(w, iid, tags="repo:aa-fork")                   # 태그 칸에서 고치면 로그가 없다
    assert note(w, iid, "aa", "open") == ""
    tracker.update(w, iid, tags="repo:bb")
    repos.pick(w, iid, "aa", where=repo_pick.WHERE_UNDO, undo=True)
    assert note(w, iid, "aa", "open") == ""


# ── 이슈 상세 ─────────────────────────────────────────────────────────

def detail(iid, **kw):
    code, html = issues.render_issue_detail("T", iid, agents={}, **kw)
    assert code == 200
    return html


def text(html):
    """아이콘을 뺀 보이는 글."""
    html = re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", html)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def part(html, name):
    """`data-rk-part` 자리 하나 — 여는 꼬리표부터 짝이 맞는 닫는 꼬리표까지."""
    m = re.search(rf'<(\w+)[^>]*data-rk-part="{name}"[^>]*>', html)
    assert m, name
    if m.group(1) == "input":
        return m.group(0)
    depth = 0
    for t in re.finditer(rf"<(/?){m.group(1)}\b", html[m.start():]):
        depth += -1 if t.group(1) else 1
        if not depth:
            return html[m.start():m.start() + t.end() + 1]


def names(html):
    return sorted(re.findall(r' data-rk-part="([\w-]+)"', html))


def where(html):
    """머리 줄의 아래 칸 글 — 없으면 None."""
    line = part(html, "line")
    return text(line[line.index('<div class="rk-where">'):]) if '<div class="rk-where">' in line else None


def buttons(html):
    return re.findall(r"<button[^>]*>", html)


PARTS = ["edit-tags", "fold", "line", "promote", "row", "row-v", "sheet", "tags", "tags-v", "tail"]


@pytest.mark.parametrize("tag,value", [
    ("repo:bb", "관제소"), ("", "안 정함 못 띄움"), ("repo:nt", "새것 못 띄움"), ("repo:ghost", "ghost 못 띄움")])
def test_설정_칸의_저장소_줄이_값을_말하고_좁은_화면에서도_보인다(w, tag, value):
    """칩이 하던 일(값을 보이고 고르는 자리로 잇기)을 설정 시트의 「저장소」 줄이 맡는다(이슈 #2309)."""
    html = detail(issue(w, tag))
    row = re.search(r'<details class="kvr rk-row[^"]*".*?</details>', html[html.index('id="iset"'):], re.S).group(0)
    assert text(part(html, "row-v")) == value and text(row).startswith(f"저장소 {value}") and "data-repo-pick" in row
    assert 'href="#iset" data-sheet' in part(html, "tail")                        # 꼬리 줄 끝의 「설정」(이슈 #20621)
    css = re.sub(r"/\*.*?\*/", "", str(ui.REPOPICK_CSS), flags=re.S)
    assert not re.search(r"\.rk-row\b[^{}]*\{[^}]*display:none", css)


def test_저장소_값이_보이는_자리는_값이_무엇이든_늘_있다(w):
    """고른 뒤 이 자리들을 서버가 다시 그린 것으로 바꾼다 — 빠진 자리는 옛 값으로 남고, 옛 태그 칸을 저장하면 저장소가 되돌아간다."""
    iids = [issue(w, t) for t in ("repo:bb", "", "repo:nt", "repo:ghost", "repo:bb,x")]
    live(w, iids[-1])
    own = re.search(r"var OWN=\[([^\]]+)\]", str(ui.REPOPICK_JS)).group(1)
    assert sorted(re.findall(r"'([\w-]+)'", own)) == PARTS                # 고른 뒤 바꾸는 이름 — 설정의 다른 줄은 안 바꾼다(#2309)
    assert [[n for n in names(detail(i)) if n in PARTS] for i in iids] == [PARTS] * 5
    seats = [names(detail(i)) for i in iids]
    assert ["watch" in s for s in seats] == [False] * 4 + [True]          # 지켜보기 줄(이슈 #20791)은 저장소가 아니라 세션이 정한다 — 산 세션은 끝의 하나뿐
    assert len({tuple(n for n in s if n != "watch") for s in seats}) == 1
    html = detail(iids[0])
    assert 'value="repo:bb"' in part(html, "tags") and 'value="repo:bb"' in part(html, "edit-tags")


def test_시트의_차례(w, tmp_path):
    iid = issue(w, "repo:bb")
    assert text(part(detail(iid), "sheet")).startswith(f"#{iid} 저장소 고르기 이 이슈에서 고른 값이다. Alpha aa ~/aa 관제소 bb ~/bb")
    live(w, iid, tmp_path / "aa" / "wt")
    html = part(detail(iid), "sheet")
    assert text(html).startswith(
        f"#{iid} 저장소 고르기 지금 세션은 옮겨 가지 않는다 ~/aa 에서 계속 돈다. 바꾸면 새로 띄우는 세션부터 새 폴더에서 돈다."
        " 앞 세션이 만든 파일은 옛 폴더에 남는다. 이 이슈에서 고른 값이다. Alpha")
    assert text(html).endswith("저장소 화면 열기") and 'href="/repos"' in html and "data-sheet-target" in html
    write_session(sessguard.root(), SID)
    assert "지금 세션 폴더를 못 읽었다. 바꾸면 새로 띄우는" in text(part(detail(iid), "sheet"))


def test_설정_칸의_저장소_줄은_태그_앞이고_시트와_같은_목록이다(w):
    iid = issue(w, "repo:bb")
    html = detail(iid)
    assert html.index('data-keep="iset-owner"') < html.index('data-keep="iset-repo"') < html.index('data-keep="iset-tags"')
    same = repo_pick.form(*issues.repo_facts(w, tracker.get(w, iid)), "T")
    assert same in part(html, "row") and same in part(html, "sheet") and "지금 세션은" not in text(part(html, "row"))
    live(w, iid)
    assert text(part(detail(iid), "row")).startswith("지금 세션은 옮겨 가지 않는다. 새로 띄우는 세션부터 바뀐다. 이 이슈에서 고른 값이다.")


def test_처음_띄우는_줄은_폴더를_말하고_바꾸기는_꼬리_줄에_있다(w):
    html = detail(issue(w, "repo:bb"))
    assert where(html) == "관제소 폴더에서 뜬다 · ~/bb"
    assert "#irepo" not in part(html, "line") and 'data-v-open="repo"' in part(html, "tail")      # 머리 줄에 「바꾸기」가 없다(이슈 #20621 결정 33)
    assert " disabled" not in part(html, "line") + part(html, "fold")


@pytest.mark.parametrize("tag,said", [
    ("repo:nt", "새것 으로 정해져 있다 · ~/nt 세션 못 띄움 · 폴더 신뢰가 없다"),
    ("repo:ghost", "등록되지 않은 저장소( ghost )로 정해져 있다 세션 못 띄움 · 등록되지 않은 저장소다")])
def test_못_띄우면_머리_줄과_접이의_띄우기가_잠긴다(w, tag, said):
    html = detail(issue(w, tag))
    fold = part(html, "fold")
    assert 'href="#irepo" data-sheet' in fold and 'href="#irepo-row">' in fold          # ⋯ 접이의 「바꾸기」는 남는다
    assert where(html) == said and text(fold).replace(" 바꾸기 바꾸기", "").startswith("이 옵션으로 띄우기 " + said)
    for name in ("line", "fold"):
        assert len(buttons(part(html, name))) == 1 and " disabled" in buttons(part(html, name))[0]


def test_고르면_잠긴_단추가_풀린다(w):
    iid = issue(w, "repo:nt")
    repos.pick(w, iid, "bb", where="가")
    html = detail(iid)
    assert " disabled" not in part(html, "fold") + part(html, "line")


GUIDE = " 지금 세션에 글을 보내면 옛 폴더에서 이어 간다."


@pytest.mark.parametrize("tag,cwd,said,lock", [
    ("repo:aa", "aa/wt", "지금 세션 Alpha ~/aa", False),
    ("repo:bb", "aa", "지금 세션 Alpha ~/aa 다음 세션 관제소 ~/bb" + GUIDE
     + " 새 폴더에서 일하게 하려면 「옵션 바꿔 띄우기」로 새로 띄운다.", False),
    ("repo:bb", "elsewhere", "지금 세션 ~/elsewhere 다음 세션 관제소 ~/bb" + GUIDE
     + " 새 폴더에서 일하게 하려면 「옵션 바꿔 띄우기」로 새로 띄운다.", False),
    ("repo:bb", "", "지금 세션 폴더를 못 읽었다 다음 세션 관제소 ~/bb", False),
    ("repo:nt", "nt", "지금 세션 새것 ~/nt 다음 세션 새것 ~/nt 세션 못 띄움 · 폴더 신뢰가 없다", True),
    ("repo:ghost", "aa", "지금 세션 Alpha ~/aa 다음 세션 ghost 세션 못 띄움 · 등록되지 않은 저장소다" + GUIDE, True)])
def test_쉬는_세션이_있으면_지금과_다음을_나란히(w, tmp_path, tag, cwd, said, lock):
    iid = issue(w, tag)
    live(w, iid, tmp_path / cwd if cwd else "")
    html = detail(iid)
    assert where(html) == said
    for name in ("line", "fold"):
        assert [" disabled" in b for b in buttons(part(html, name))] == [lock]


def test_일하는_세션에는_지금_없는_접이를_권하지_않는다(w, tmp_path):
    iid = issue(w, "repo:bb")
    live(w, iid, tmp_path / "aa", status="busy")
    html = detail(iid)
    assert where(html).endswith("새 폴더에서 일하게 하려면 이 세션이 쉴 때 「옵션 바꿔 띄우기」로 새로 띄운다.")
    assert 'class="lfold"' not in html


@pytest.mark.parametrize("tag", ["repo:bb", "repo:nt", ""])
@pytest.mark.parametrize("cwd", ["", "aa"])
def test_머리_줄_조각이_쪽과_같은_말을_한다(w, tmp_path, tag, cwd):
    iid = issue(w, tag)
    if cwd:
        live(w, iid, tmp_path / cwd)
    code, frag = next_view.render_line_fragment("T", iid)
    line = part(detail(iid), "line")
    assert code == 200 and where(frag) and where(frag) == where(line) and buttons(frag) == buttons(line)


def test_세션_목록을_짓는_동안의_머리_줄은_다_지을_때까지_다시_받는다(w, monkeypatch):
    """저장소를 바꾸면 세션 목록 캐시가 지워진다 — 조각도 「확인 중」이면 물러서며 다시 받을 주소가 있어야 단추가 돌아온다."""
    iid = issue(w, "repo:bb")
    assert " data-refetch=" not in next_view.render_line_fragment("T", iid)[1]
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), sessionlist.PENDING))
    frag = next_view.render_line_fragment("T", iid)[1]
    assert f' data-refetch="/issues/{iid}/todoline?' in frag and where(frag) == "관제소 폴더에서 뜬다 · ~/bb"


def test_끝난_이슈와_조정_이슈의_머리_줄은_그대로다(w):
    done, coord = issue(w, "repo:bb"), issue(w, "조정,repo:nt")
    tracker.update(w, done, state="done")
    for iid in (done, coord):
        html = detail(iid)
        assert where(html) is None and 'class="btn sm rk-lock"' not in html
        assert text(part(html, "row-v"))                        # 값은 설정 칸의 줄이 말한다
    bad = issue(w, "repo:nt")
    tracker.update(w, bad, state="done")
    html = detail(bad)
    assert where(html) is None and "세션 못 띄움 · 폴더 신뢰가 없다" in text(part(html, "fold"))      # 잠긴 자리가 까닭을 말한다


def test_못_띄우면_계보_카드의_띄우기_자리가_없다(w, monkeypatch):
    monkeypatch.setattr(next_view, "_chain_turn", lambda conn, row, rows: {
        "kind": "broken", "broken": {"code": "B9", "at": ""}, "word": "끊김", "short": ""})
    assert "회차 띄우기" in next_view.render_chainact(w, issue(w, "repo:bb"), token="T")
    assert next_view.render_chainact(w, issue(w, "repo:nt"), token="T") == ""


def test_저장소_판정은_쪽마다_한_번이다(w, monkeypatch):
    real, n = repo_state.judge_all, []
    monkeypatch.setattr(repo_state, "judge_all", lambda conn, **kw: n.append(1) or real(conn, **kw))
    detail(issue(w, "repo:bb"))
    assert len(n) == 1


def test_저장소를_못_재도_상세는_선다(w, monkeypatch):
    monkeypatch.setattr(repo_state, "judge_all", lambda conn, **kw: 1 / 0)
    html = detail(issue(w, "repo:bb"))
    assert where(html) is None and ' id="irepo"' not in html and "아직 안 띄웠다" in text(part(html, "line"))


def test_팀으로_올리기는_고른_뒤_다시_그리는_자리_안에_있다(w, monkeypatch):
    monkeypatch.setattr(issues, "_team_up_html", lambda token, iid, back, data: ("", '<div class="card">팀으로 올리기</div>'))
    assert "팀으로 올리기" in part(detail(issue(w, "repo:bb")), "promote")


def test_바꾸고_온_주소를_콘솔이_읽는다(w):
    iid, other = issue(w, "repo:aa"), issue(w)
    for i in (iid, other):
        repos.pick(w, i, "bb", where=repo_pick.WHERE_FIELD)

    def note_in(path):
        with LiveConsole() as c:
            return re.findall(r"<div hidden data-rk-moved[^>]*>", c.get(path)[1])
    assert [' data-undo="aa"' in n for n in note_in(f"/issues/{iid}?repoed=aa&repoed_kind=open")] == [True]
    assert [' data-undo=""' in n for n in note_in(f"/issues/{other}?repoed=&repoed_kind=open")] == [True]
    assert note_in(f"/issues/{iid}?repoed=bb&repoed_kind=open") == note_in(f"/issues/{iid}") == []


# ── 다시 고르기: 머지 잠금과 어긋남 줄(이슈 #20179 판 5 작업 6) ────────────────────────

def test_머지_요청이_줄에_서_있으면_시트와_설정_칸이_고르기_전에_잠긴다(w):
    iid = issue(w, "repo:bb")
    html = detail(iid)
    assert "<p class=\"rk-tail rk-merge\">" not in html
    queued(w, iid)
    html = detail(iid)
    for name in ("sheet", "row"):
        p = part(html, name)
        assert "머지 요청이 Alpha 줄에 있다 — 끝나거나 빼고 바꾼다" in text(p)
        assert all(" disabled" in r for r in re.findall(r"<input[^>]*type=\"radio\"[^>]*>", p))
        assert " disabled" in buttons(p)[-1]


def test_어긋남_줄은_시트와_설정_칸_둘_다에_서고_맞다로_닫는다(w):
    iid = titled(w, "관제소 화면 고치기", "repo:aa")
    html = detail(iid)
    for name in ("sheet", "row"):
        assert "제목은 관제소 — 꼬리표가 정본이다 맞다" in text(part(html, name))
    assert repo_pick.handle_post(iid, form(confirm="1"))[0] == 200
    html = detail(iid)
    assert "<div class=\"rk-mismatch\">" not in html
