"""이슈 #20179 판 5 작업 3 — 「안 정함」 정리 칸의 고르는 판 서버 몫: 판 조각(`repo_panel`)·`GET /issues/<N>/repopanel`·`POST /issues/<N>/repo` 의
`where`·`key=none`·사람 설정 `repo.pick_advance`·세 보기의 스크립트. 판 스크립트의 동작은 `tests/test_repo_panel_js.py` 가 잰다."""
import json
import re

import pytest

import auth
import config
import defaults
import flow_view as fv
import made_view as mv
import people
import repo_panel
import repo_pick
import repos
import settings_page
import sitecfg
import tracker
import ui
from helpers import LiveConsole
from test_repo_pick import MERGE_WAITING, TOKEN, issue, post, queued, tags, team, w  # noqa: F401 — 픽스처 재사용


@pytest.fixture(autouse=True)
def _site(monkeypatch, tmp_path):
    """제안 표 — 꼬리표 `bug` 는 관제소(`bb`), 제목 낱말 「문의」는 저장소 없음."""
    p = tmp_path / "site.toml"
    p.write_text('[repo_suggest.bb]\ntags = ["bug"]\n[repo_suggest.none]\nwords = ["문의"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    yield
    sitecfg.reset_for_tests()


def frag(conn, iid):
    html = repo_panel.render(conn, iid, "TOK")
    assert html is not None
    return html


def radios(html):
    return re.findall(r'<input type="radio" name="key" value="([^"]*)"( checked)?( disabled)?>', html)


def attr(html, name):
    return re.search(rf'<div class="rp" data-rp[^>]*? {name}="([^"]*)"', html).group(1)


def rows(html):
    """`{키: <li> 한 줄}`."""
    return {m.group(1): m.group(0) for m in re.finditer(r'<li><label[^>]*><input type="radio" name="key" value="([^"]*)".*?</li>', html, re.S)}


# ── 조각 ────────────────────────────────────────────────────────────────────

def test_안_정함_이슈의_판은_라디오가_저장소_뒤_저장소_없음까지고_아무것도_고르지_않는다(w):
    html = frag(w, issue(w, "bug"))
    got = radios(html)
    assert [g[0] for g in got] == ["aa", "bb", "off", "nt", "aa-fork", "none"]      # 등록 차례 + 「저장소 없음」, 「안 정함」 줄은 없다
    assert not any(g[1] for g in got)                                               # 제안은 짚기만 한다 — 고르지 않는다
    assert [g[0] for g in got if g[2]] == ["off", "nt"]                             # 세션을 못 띄우는 저장소는 잠겼다
    assert (attr(html, "data-rp-kind"), attr(html, "data-rp-sug"), attr(html, "data-rp-cur")) == ("sort", "bb", "")
    assert 'action="/issues/%d/repo"' % tracker.connect().execute("SELECT max(id) m FROM issue").fetchone()["m"] in html
    assert 'name="token" value="TOK"' in html and "data-repo-pick" not in html      # repopick.js 의 즉시 저장 길을 타지 않는다
    assert ">1~6 · Enter 는 짚인 줄<" in html                                         # 번호 규칙: 줄 수(등록 다섯 + 저장소 없음)


def test_제안_줄에_표지가_서고_까닭이_머리에_선다(w):
    iid = issue(w, "bug")
    html = frag(w, iid)
    assert text(html).startswith(f"#{iid} 고르기 시험 bug 제안 관제소 — 꼬리표 bug · 이슈 열기")
    r = rows(html)
    assert f'<span class="rk-chip">{repo_panel.CHIP_SUGGEST}</span>' in r["bb"]
    assert "rk-chip" not in "".join(v for k, v in r.items() if k != "bb")
    assert f'href="/issues/{iid}" data-rp-open>이슈 열기<kbd>o</kbd>' in html
    # 제안이 「저장소 없음」(제목 낱말)이면 그 줄에 선다
    n = tracker.create(w, "고객 문의 정리", size="S")
    assert attr(frag(w, n), "data-rp-sug") == repos.NO_REPO and "rk-chip" in rows(frag(w, n))[repos.NO_REPO]


def test_제안이_없으면_그_말이_서고_짚는_줄이_없다(w):
    html = frag(w, issue(w, "x"))
    assert attr(html, "data-rp-sug") == "" and repo_panel.NO_SUGGEST in text(html) and "rk-chip" not in html


def test_꼬리표가_있는_이슈의_판은_어긋남_판이고_지금_줄을_다시_고르면_맞다다(w):
    iid = tracker.create(w, "관제소 점검", size="S", tags="repo:aa")
    html = frag(w, iid)
    assert (attr(html, "data-rp-kind"), attr(html, "data-rp-cur"), attr(html, "data-rp-sug")) == ("mis", "aa", "bb")
    assert [g[0] for g in radios(html) if g[1]] == ["aa"]                           # 지금 저장소가 골라져 있다
    r = rows(html)
    assert repo_panel.CHIP_NOW in r["aa"] and repo_panel.CHIP_TITLE in r["bb"]
    assert "지금 Alpha — 제목은 관제소" in text(html)
    # 어긋나지 않으면(제목에 다른 저장소 이름이 없다) 짚는 줄이 없다
    ok = frag(w, tracker.create(w, "아무 제목", size="S", tags="repo:aa"))
    assert attr(ok, "data-rp-sug") == "" and "지금 Alpha" in text(ok) and repo_panel.CHIP_TITLE not in ok


def test_머지_요청이_줄에_선_이슈는_모든_줄이_잠기고_까닭이_선다(w):
    iid = issue(w, "bug")
    queued(w, iid)
    html = frag(w, iid)
    assert all(g[2] for g in radios(html)) and "머지 요청이" in text(html) and "끝나거나 빼고 바꾼다" in text(html)


def test_팀_이슈는_팀_저장소_밖_줄이_잠기고_팀_꼬리가_선다(team):
    team.execute("INSERT INTO issue(id,title,size,tags,parent_id,created,updated) VALUES(160,'팀 정리','S','',NULL,'t','t')")
    team.commit()
    html = frag(team, 160)
    assert {g[0]: bool(g[2]) for g in radios(html)} == {"aa": False, "bb": True, "off": True, "nt": True, "aa-fork": True, "none": True}
    assert attr(html, "data-rp-team") == "aa" and repo_pick.TEAM_LOCK in rows(html)["bb"]
    assert "팀 저장소" in rows(html)["aa"]


def test_고르면_다음_이슈로는_사람_설정이고_판_뿌리가_스크립트에_넘긴다(w):
    spec = defaults.spec("repo.pick_advance")
    assert (spec.scope, spec.kind, spec.default, spec.group) == ("person", "bool", "1", "ui")
    assert "repo.pick_advance" in people.PERSON_KEYS and defaults.form_name("repo.pick_advance") == "repo_pick_advance"
    iid = issue(w, "bug")
    on = frag(w, iid)
    assert attr(on, "data-rp-adv") == "1" and re.search(r'<input type="checkbox" data-rp-box checked>고르면 다음 이슈로', on)
    assert attr(on, "data-rp-set") == "/settings/save"
    # 끄개가 부르는 길(`/settings/save` 의 부분 POST — 보낸 키만 쓴다)이 이 값을 바꾼다
    assert settings_page.handle_save({"repo_pick_advance": ["0"]})[0] == 200
    off = frag(w, iid)
    assert attr(off, "data-rp-adv") == "0" and "data-rp-box>" in off and "data-rp-box checked" not in off
    settings_page.handle_save({"repo_pick_advance": ["1"]})
    assert attr(frag(w, iid), "data-rp-adv") == "1"
    assert defaults.get(w, "repo.pick_advance", auth.acting_user()) is True


def test_고르면_다음_이슈로를_팀이_잠그면_끄개가_꺼지고_설정_링크가_선다(w):
    """안 잠겼으면 판 조각은 종전 그대로(`disabled` 도 링크도 없다). 잠기면(이슈 #20575) 잠근 값이 이기고 끄개가 꺼진다."""
    iid = issue(w, "bug")
    plain = frag(w, iid)
    assert "disabled" not in plain.split("rp-foot")[1] and "tlock" not in plain
    w.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('team.srv.cs.repo.pick_advance', ?, 't')",
              (json.dumps({"value": "0", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    w.commit()
    got = frag(w, iid)
    assert attr(got, "data-rp-adv") == "0"
    assert '<input type="checkbox" data-rp-box disabled>고르면 다음 이슈로</label><a class="tlock"' in got
    assert 'href="/settings?at=repo.pick_advance"' in got and "팀이 잠갔다 — 설정에서 보기" in got


def test_없는_이슈는_404다(w):
    assert repo_panel.render(w, 99999, "T") is None
    code, html = repo_panel.render_fragment("T", 99999)
    assert code == 404 and repo_panel.GONE in html


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


# ── 길 ──────────────────────────────────────────────────────────────────────

def test_GET_길은_조각을_내고_읽기만_한다(w):
    iid = issue(w, "bug")
    with LiveConsole() as c:
        st, body = c.get(f"/issues/{iid}/repopanel")
        assert st == 200 and f'data-rp-iid="{iid}"' in body and attr(body, "data-rp-sug") == "bb"
        assert c.get("/issues/99999/repopanel")[0] == 404
    assert tags(w, iid) == "bug"


def test_where_는_서버가_정한_글로_로그에_남는다(w):
    iid, mis = issue(w, "bug"), tracker.create(w, "관제소 점검", size="S", tags="repo:aa")
    assert repo_pick.handle_post(iid, {"key": ["bb"], "where": ["sort"]})[0] == 200
    assert repo_pick.handle_post(mis, {"key": ["bb"], "where": ["mis"]})[0] == 200
    odd = issue(w, "")
    assert repo_pick.handle_post(odd, {"key": ["bb"], "where": ["<script>"]})[0] == 200          # 화면이 보낸 글을 로그에 싣지 않는다
    assert [r["text"].split(" — ")[1] for i in (iid, mis, odd) for r in tracker.logs(w, i) if r["text"].startswith("[저장소]")] == [
        "안 정함 칸에서 골랐다", "어긋남 절에서 골랐다", repo_pick.WHERE_ISSUE]
    assert repo_pick.handle_post(iid, {"key": [""], "where": ["sort"], "undo": ["1"]})[0] == 200
    assert picked_logs(w, iid)[0].endswith(f" — {repo_pick.WHERE_UNDO}")                         # 되돌리기는 그 글


def picked_logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith("[저장소]")]


@pytest.fixture
def neutral(w, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "neutral"))
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb", "off", "aa-fork", "neutral")}}), encoding="utf-8")
    return w


def test_key_none_이_길_끝까지_받아진다(neutral):
    """정리 칸 판이 고른 「저장소 없음」(`none`) — 폼 길(`POST /issues/<N>/repo`)이 받아 태그·로그·알림 글을 내고 되돌리기도 된다."""
    w = neutral
    iid = issue(w, "bug")
    with LiveConsole() as c:
        st, body, _loc = post(c, iid, {"key": repos.NO_REPO, "where": "sort"})
        said = f"#{iid} 저장소를 저장소 없음으로 바꿨다. 새로 띄우는 세션부터다"
        assert (st, body) == (200, {"ok": True, "changed": True, "prev": "", "key": "none", "toast": said, "said": said,
                                    "undo": {"key": "", "undo": "1", "was": "none"}})
        assert tags(w, iid) == "bug,repo:none" and repos.issue_tag_repo(w, iid) == "none"
        assert picked_logs(w, iid) == ["[저장소] 안 정함 → 저장소 없음 — 안 정함 칸에서 골랐다"]
        assert post(c, iid, {"key": "", "undo": "1", "where": "sort"})[1]["toast"] == f"#{iid} 저장소를 안 정함으로 되돌렸다"
    assert tags(w, iid) == "bug"


def test_key_none_은_머지_요청이_선_이슈에서_거절된다(neutral):
    w = neutral
    q = issue(w, "bug")
    queued(w, q)
    with LiveConsole() as c:
        st, body, _ = post(c, q, {"key": repos.NO_REPO, "where": "sort"})
        assert st == 409 and body["ok"] is False and body["toast"] == f"{MERGE_WAITING}. 아무것도 바꾸지 않았다"
    assert tags(w, q) == "bug"


def test_key_none_은_팀_이슈에서_거절된다(team):
    team.execute("INSERT INTO issue(id,title,size,tags,parent_id,created,updated) VALUES(160,'팀 정리','S','',NULL,'t','t')")
    team.commit()
    code, body = repo_pick.handle_post(160, {"key": [repos.NO_REPO], "where": ["sort"]})
    said = f"{repos.TEAM_ONLY}. 아무것도 바꾸지 않았다"
    assert code == 409 and body == {"ok": False, "toast": said, "said": said} and tags(team, 160) == ""


def test_key_none_은_저장소_없음에서_세션을_못_띄우면_거절한다(w, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NEUTRAL_DIR", str(tmp_path / "nowhere"))       # 폴더 신뢰가 없다
    iid = issue(w, "bug")
    code, body = repo_pick.handle_post(iid, {"key": [repos.NO_REPO], "where": ["sort"]})
    assert code == 409 and body["ok"] is False and tags(w, iid) == "bug"


# ── 세 보기가 스크립트를 싣는다 ────────────────────────────────────────────────

@pytest.fixture
def lists(w):
    tracker.create(w, "그냥 제목", size="S", tags="bug")
    ui.set_scope("", None)
    yield
    ui.clear_scope()


def _order(html):
    return [html.find(x) for x in (ui.REPOPICK_JS, ui.REPOPANEL_JS)]


def test_이슈_목록_두_보기가_고르는_판_스크립트를_저장_길_뒤에_싣는다(lists):
    pages = {"flow": fv.render_page("T"), "made": mv.render_page({}, today="2026-12-04", token="T")}
    for name, h in pages.items():
        a, b = _order(h)
        assert 0 <= a < b, name                                                    # 저장 길(`wdParts.post`)이 먼저
        assert ui.REPOPICK_CSS_URL in h, name                                      # 판 스타일은 `repopick.css`(새 이슈 판 접이와 같은 자산)
    # 알림 엔진: 차례별은 인라인(이미 서 있다), 만든 순은 내용주소 자산으로 잇는다
    assert f'<script src="{ui.SWIPE_JS_URL}">' not in pages["flow"] and pages["flow"].count(f"<script>{ui.SWIPE_JS}</script>") == 1
    assert f'<script src="{ui.SWIPE_JS_URL}"></script>' in pages["made"]
    assert "wf-row" in pages["flow"] or "data-repo-pick" in pages["flow"]


def test_판_스크립트가_읽는_이름이_서버와_맞는다():
    js = str(ui.REPOPANEL_JS)
    for name in ("data-rp-iid", "data-rp-kind", "data-rp-sug", "data-rp-cur", "data-rp-adv", "data-rp-team", "data-rp-set",
                 "data-rp-open", "data-rp-left", "data-rp-slot", "data-rp-box"):
        assert name in js, name
    assert defaults.form_name("repo.pick_advance") in js                        # 끄개가 보내는 칸 이름
    assert set(repo_pick.WHERE_PANEL) == {"sort", "mis"}
    assert "wdParts" in js and "post:post,outcome:outcome" in str(ui.REPOPICK_JS)       # 저장·답 읽기는 repopick.js 의 길을 같이 쓴다
