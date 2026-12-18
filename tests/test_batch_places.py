"""배치 화면 자리 판·갈래·머지 큐 줄·조각 자리(이슈 #20223 판 1 Task 3, 설계서 2.2·2.2.1·2.5, 시안 r3).

가짜 저장소 둘(`helpers.FAKE_MERGE_REPOS` 의 edge·claude)을 등록 표에 세운다 — edge 는 팀 저장소(`team=1`)다. 자기 저장소는
claude(`config.SELF_REPO`)이고, 카탈로그 항목은 가짜 셋(핵심·edge 를 밝힌 플러그인·밝히지 않은 플러그인)이다.
"""
import datetime as _dt
import re

import pytest

import autorepair
import batch
import config
import plugin_registry
import repos
import tracker
from helpers import FAKE_MERGE_REPOS, mark_catalog_registered

OLD = "2026-11-01T00:00:00"
NOW = "2026-12-03T21:23:00"      # 목요일
GOOD = ("2026-12-03T08:03:00", 1, "끝")
BAD = ("2026-12-03T08:03:00", 0, "종료 1")

MANI = """schema = 1
[repo]
base = "main"
[gate]
cmd = ["x"]
[[jobs]]
key = "cmd"
action = "command"
run = ["true"]
when = [{ at = "02:00" }]
"""


def _repo(conn, key, *, team=False, text=MANI):
    row = FAKE_MERGE_REPOS[key]
    repos.add(conn, key, github=row["github"], base="main", label=row["label"])
    conn.execute("INSERT INTO executor_repo(executor_id,repo_key,local_path,trusted,manifest_sha,manifest_ok,manifest_text,"
                 "manifest_error,reported_at) VALUES('local',?,?,1,'abc1234',1,?,'',?)", (key, "/없는/자리", text, OLD))
    conn.execute("UPDATE repo SET team=?, created=?, updated=? WHERE key=?", (int(team), OLD, OLD, key))
    conn.commit()


def _add(conn, key, *, cat="", repo="", on=True, runs=(), at="", updated=OLD):
    jid = tracker.batch_job_create(conn, key, cat, key, enabled=on, repo_key=repo)
    if at:
        tracker.batch_sched_add(conn, jid, "*", at)
    for when, ok, detail in runs:
        conn.execute("INSERT INTO batch_run(job_id,schedule_id,at,slot,ok,detail) VALUES(?,NULL,?,'',?,?)", (jid, when, ok, detail))
    conn.execute("UPDATE batch_job SET created=?, updated=? WHERE id=?", (OLD, updated, jid))
    conn.commit()
    return jid


@pytest.fixture
def cat(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ("claude", "tools/watchdog"))
    monkeypatch.setitem(batch.CATALOG, "t-core", {"name": "핵심", "action": "command", "run": "x"})
    monkeypatch.setitem(batch.CATALOG, "t-edge", {"name": "edge 플러그인", "action": "command", "run": "x", "plugin": "p",
                                                  "owner": "edge"})
    monkeypatch.setitem(batch.CATALOG, "t-out", {"name": "밖 플러그인", "action": "command", "run": "x", "plugin": "p"})
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "batch.footer", [])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "batch.place", [])


@pytest.fixture
def world(conn, cat):
    """edge(팀) 다음 claude(자기 저장소) 차례로 등록 — 자기 저장소가 그래도 첫 판이다."""
    _repo(conn, "edge", team=True)
    _repo(conn, "claude")
    ids = {
        "core": _add(conn, "core", cat="t-core", runs=[GOOD]),
        "core_bad": _add(conn, "core_bad", cat="t-core", runs=[BAD]),
        "edge_pl": _add(conn, "edge_pl", cat="t-edge", runs=[GOOD]),
        "edge_card": _add(conn, "repo.edge.cmd", repo="edge", runs=[BAD]),
        "claude_card": _add(conn, "repo.claude.cmd", repo="claude", runs=[GOOD], at="02:00"),
        "out": _add(conn, "out", cat="t-out", runs=[GOOD]),
        "gone": _add(conn, "gone", cat="t-gone-zz", on=False),
        "orphan": _add(conn, "repo.edge.gone", repo="edge", on=False),
    }
    mark_catalog_registered(conn)
    conn.commit()
    return ids


def _page(**kw):
    return batch.render_page("tok", now=kw.pop("now", NOW), **kw)


def _text(h):
    h = re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).strip()


def _root(html):
    return html[html.index("<div data-wd-tiles>"):html.index('<div class="fbox-zero"')]


def _panels(html):
    """`{주소 키: 판 HTML}` — 문서 차례."""
    parts = _root(html).split('<details class="bt-sec')[1:]
    return {re.search(r'id="bt-place-([^"]+)"', p).group(1): p for p in parts}


def _panel_tag(p):
    return '<details class="bt-sec' + p[:p.index(">") + 1]


def _tabs(html):
    strip = re.search(r'<div class="bt-tabs" role="tablist" aria-label="자리" data-bt-tabs>(.*?)</div>', html, re.S).group(1)
    return re.findall(r'<a class="tab"[^>]*>.*?</a>', strip)


def _tiers(p):
    """판 안 갈래 `[(data-tier, data-run, 머리 글, 갈래 HTML)]`."""
    out = []
    for s in p.split('<section class="bt-tier"')[1:]:
        m = re.match(r' data-tier="(\w+)" data-run="(\w+)"><h3 class="bt-th">(.*?)</h3>', s, re.S)
        out.append((m.group(1), m.group(2), _text(m.group(3)), s))
    return out


def _ids(h):
    return [int(x) for x in re.findall(r'<article [^>]*data-key="job-(\d+)"', h)]


# ── 판 차례·탭 ────────────────────────────────────────────────────────────

def test_panel_order_is_tab_order_self_first(world):
    html = _page()
    assert list(_panels(html)) == ["claude", "edge", "personal", "old"]
    tabs = _tabs(html)
    assert [re.search(r'data-tab="([^"]+)"', t).group(1) for t in tabs] == ["claude", "edge", "personal", "old"]
    assert [_text(t) for t in tabs][2:] == ["저장소 밖", "옛 행"]
    assert _text(tabs[0]).startswith("claude-home") and _text(tabs[1]).startswith("EdgeSquare")
    assert html.index("data-bt-tabs") < html.index("<div data-wd-tiles>")


def test_panel_ids_and_tab_links(world):
    html = _page()
    for key, p in _panels(html).items():
        tag = _panel_tag(p)
        assert f'id="bt-place-{key}"' in tag and 'role="tabpanel"' in tag and f'aria-labelledby="tab-{key}"' in tag
        assert "data-bt-sec" in tag and f'data-place-key="{key}"' in tag
    for t in _tabs(html):
        key = re.search(r'data-tab="([^"]+)"', t).group(1)
        assert f'href="#place-{key}"' in t and f'id="tab-{key}"' in t and f'aria-controls="bt-place-{key}"' in t
        assert 'role="tab"' in t and "data-th" in t


def test_empty_place_has_no_panel(conn, cat):
    _repo(conn, "edge", team=True)
    _repo(conn, "claude")
    _add(conn, "core", cat="t-core", runs=[GOOD])
    mark_catalog_registered(conn)
    html = _page()
    assert list(_panels(html)) == ["claude"]                  # edge 는 잡도 조각도 없다, 저장소 밖·옛 행도 없다
    assert len(_tabs(html)) == 1


def test_only_the_stale_panel_is_closed(world):
    for key, p in _panels(_page()).items():
        assert _panel_tag(p).endswith(" open>") == (key != "old"), key


def test_sel_on_first_troubled_panel_else_first(world, conn):
    tags = {k: _panel_tag(p) for k, p in _panels(_page()).items()}
    assert [k for k, t in tags.items() if 'class="bt-sec sel"' in t] == ["claude"]
    conn.execute("DELETE FROM batch_run WHERE job_id=?", (world["core_bad"],))
    conn.commit()
    tags = {k: _panel_tag(p) for k, p in _panels(_page()).items()}
    assert [k for k, t in tags.items() if " sel" in t] == ["edge"]           # 탈은 edge 카드 잡에만 남았다
    conn.execute("DELETE FROM batch_run WHERE job_id=?", (world["edge_card"],))
    conn.commit()
    tags = {k: _panel_tag(p) for k, p in _panels(_page()).items()}
    assert [k for k, t in tags.items() if " sel" in t] == ["claude"]         # 탈이 없으면 첫 판
    assert all('data-trouble="0"' in t for t in tags.values())


def test_tab_marks_count_trouble_including_card_jobs(world):
    tabs = {re.search(r'data-tab="([^"]+)"', t).group(1): t for t in _tabs(_page())}
    assert '<i class="mk dg" aria-hidden="true"></i><span class="tc">1</span>' in tabs["claude"]
    assert '<span class="tc">1</span>' in tabs["edge"] and 'aria-label="EdgeSquare — 지금도 실패·놓침 1"' in tabs["edge"]
    assert "mk dg" not in tabs["personal"] and "mk dg" not in tabs["old"]
    assert 'aria-label="저장소 밖"' in tabs["personal"]


def test_panel_head_counts_include_card_jobs_and_miss_only_when_any(world, conn):
    ps = _panels(_page())
    head = _text(re.search(r'<summary class="bt-sh">(.*?)</summary>', ps["edge"], re.S).group(1))
    assert head == "EdgeSquare 실패 1 · 켜짐 2 · 꺼짐 0"                 # 플러그인 잡 하나 + 카드 잡 하나
    assert "놓침" not in head
    assert 'data-bad="1"' in _panel_tag(ps["edge"]) and 'data-trouble="1"' in _panel_tag(ps["edge"])
    assert _text(re.search(r'<summary class="bt-sh">(.*?)</summary>', ps["old"], re.S).group(1)) == "옛 행 꺼짐 2"
    miss = _add(conn, "miss", cat="t-out", at="08:00", runs=[("2026-12-02T08:03:00", 1, "끝")])
    conn.execute("UPDATE batch_schedule SET created=?, updated=? WHERE job_id=?", (OLD, OLD, miss))
    conn.commit()
    p = _panels(_page())["personal"]
    assert _text(re.search(r'<summary class="bt-sh">(.*?)</summary>', p, re.S).group(1)) == "저장소 밖 실패 0 · 놓침 1 · 켜짐 2 · 꺼짐 0"


# ── 갈래 ─────────────────────────────────────────────────────────────────

def test_tiers_stand_in_every_running_place_not_in_stale(world):
    ps = _panels(_page())
    assert [(t[0], t[1], t[2].split(" 실패")[0]) for t in _tiers(ps["claude"])] == [("mine", "here", "개인 · 이 관제소가 돌린다")]
    assert [(t[0], t[1], t[2].split(" 실패")[0]) for t in _tiers(ps["edge"])] == [("team", "here", "공용 · 이 관제소가 돌린다")]
    assert [(t[0], t[1], t[2].split(" 실패")[0]) for t in _tiers(ps["personal"])] == [("mine", "here", "개인 · 이 관제소가 돌린다")]
    assert _tiers(ps["old"]) == [] and "bt-th" not in ps["old"]


def test_team_repo_jobs_are_shared_others_personal(world):
    ps = _panels(_page())
    edge = _tiers(ps["edge"])[0]
    assert _ids(edge[3]) == [world["edge_pl"]]
    assert _ids(_tiers(ps["claude"])[0][3]) == [world["core_bad"], world["core"]]
    assert _ids(_tiers(ps["personal"])[0][3]) == [world["out"]]
    assert set(_ids(ps["old"])) == {world["gone"], world["orphan"]}
    assert edge[2] == "공용 · 이 관제소가 돌린다 실패 1 · 켜짐 2 · 꺼짐 0"
    assert batch.TIER_MINE[2:] == ("개인", "이 관제소가 돌린다") and batch.TIER_TEAM[2:] == ("공용", "이 관제소가 돌린다")
    assert batch.TIER_SERVER[2:] == ("공용", "팀 서버가 돌린다")


def test_lead_lines(world):
    ps = _panels(_page())
    assert f'<p class="bt-lead">{batch.PLACE_OUT_LEAD}</p>' in ps["personal"]
    assert batch.PLACE_OUT_LEAD == "어느 저장소에도 속하지 않은 플러그인 잡"
    assert f'<p class="bt-lead">{batch.PLACE_STALE_LEAD}<span class="ld-n"> · 꺼짐 2</span></p>' in ps["old"]
    assert "bt-lead" not in ps["claude"] and "bt-lead" not in ps["edge"]


def test_on_tiles_sit_in_the_phone_fold(world):
    tier = _tiers(_panels(_page())["claude"])[0][3]
    ons = tier[tier.index('<details class="bt-ons" data-bt-ons open>'):]
    assert _ids(ons) == [world["core"]] and "켜짐 1개" in _text(ons[:ons.index("</summary>")])
    assert tier.index(f'data-key="job-{world["core_bad"]}"') < tier.index("bt-ons")


# ── 머지 큐 줄 ────────────────────────────────────────────────────────────

def _mq(h):
    m = re.search(r'<a class="bt-mq[^"]*"[^>]*>.*?</a>', h, re.S)
    return m.group(0) if m else ""


def test_mq_line_right_under_the_first_tier_head(world):
    ps = _panels(_page())
    for key in ("claude", "edge"):
        tier = _tiers(ps[key])[0][3]
        after = tier[tier.index("</h3>") + 5:]
        assert after.startswith('<a class="bt-mq'), key
    assert _mq(ps["personal"]) == "" and _mq(ps["old"]) == ""


def test_mq_line_links_to_the_first_troubled_job(world):
    ps = _panels(_page())
    bad = _mq(ps["edge"])
    assert f'href="/settings?job={world["edge_card"]}#merge-edge"' in bad and 'class="bt-mq bad"' in bad
    assert f'data-mq-repo="edge" data-mq-job="{world["edge_card"]}"' in bad
    assert _text(bad) == "머지 큐 작업 1개 — 머지 큐 설정에서 본다 지금도 실패 · repo.edge.cmd · 7일 실패 1 · 마지막 실패 12-03 08:03"
    ok = _mq(ps["claude"])
    assert 'href="/settings#merge-claude"' in ok and 'class="bt-mq"' in ok and 'data-mq-job=""' in ok
    assert _text(ok) == "머지 큐 작업 1개 — 머지 큐 설정에서 본다 켜짐 1 · 지난 실행 12-03 08:03 · 다음 12-04 02:00"
    assert "account_tree" in ok and "지난 실패" not in bad
    find = re.search(r'data-wd-mq="([^"]*)"', bad).group(1)
    assert find.split() == ["EdgeSquare", "edge", "repo.edge.cmd", "repo.edge.cmd"]


MANI3 = MANI.replace('key = "cmd"', 'key = "a"') + "".join(f"""[[jobs]]
key = "{k}"
action = "command"
run = ["true"]
when = [{{ at = "08:00" }}]
""" for k in ("b", "c"))


def test_mq_line_puts_failures_first_newest_first_and_lands_on_the_first(conn, cat):
    """카드 차례는 놓침 → 옛 실패 → 새 실패이지만, 줄은 실패 먼저·최근 먼저(r2 판단 11)이고 착지는 그 첫 잡(판단 60·63)."""
    _repo(conn, "claude", text=MANI3)
    miss = _add(conn, "repo.claude.a", repo="claude", at="08:00", runs=[("2026-12-02T08:03:00", 1, "끝")])
    old = _add(conn, "repo.claude.b", repo="claude", at="08:00", runs=[("2026-12-02T08:03:00", 0, "종료 1")])
    new = _add(conn, "repo.claude.c", repo="claude", at="08:00", runs=[BAD])
    conn.execute("UPDATE batch_schedule SET created=?, updated=?", (OLD, OLD))
    mark_catalog_registered(conn)
    conn.commit()
    line = _mq(_panels(_page())["claude"])
    assert f'href="/settings?job={new}#merge-claude"' in line and f'data-mq-job="{new}"' in line
    rows = [_text(b) for b in line.split('<span class="mq-b">')[1:]]
    assert [r.split(" · ")[:2] for r in rows] == [["지금도 실패", "repo.claude.c"], ["지금도 실패", "repo.claude.b"],
                                                  ["예정 실행 놓침", "repo.claude.a"]]
    assert rows[2].endswith("12-03 08:00 몫 기록 없음") and miss and old


def test_card_jobs_are_not_tiles(world):
    html = _page()
    for jid in (world["edge_card"], world["claude_card"]):
        assert f'data-key="job-{jid}"' not in html


# ── 건강 줄 ──────────────────────────────────────────────────────────────

def _health(html):
    return re.search(r'<p class="bt-health [^"]*">(.*?)</p>', html, re.S).group(1)


def test_health_line_links_each_troubled_place(world):
    h = _health(_page())
    assert '<span class="bt-hp">(<a href="#place-claude">claude-home 1</a> · <a href="#place-edge">EdgeSquare 1</a>)</span>' in h
    assert _text(h).startswith("지금도 실패 2 ( claude-home 1 · EdgeSquare 1 ) — 놓침 0 · 7일 안 회복 0 (21:23 기준)")


def test_stale_failure_is_not_in_the_health_total_or_subtitle(world, conn):
    """옛 행 판에는 탈 표지가 없다(판단 85) — 그 탈을 건강 줄·부제가 세면 자리 합 = 부제(판단 87)가 깨진다."""
    _add(conn, "gone-bad", cat="t-gone-zz", runs=[BAD])
    html = _page()
    assert _text(_health(html)).startswith("지금도 실패 2 ")
    sub = _text(re.search(r'<p class="sub">(.*?)</p>', html).group(1))
    assert sub == "켜짐 7 · 지금도 실패 2 · 놓침 0 · 10분마다 확인"            # 켜짐은 옛 행 판 머리 수(켜짐 1)까지 센다
    assert 'data-trouble="0" data-bad="0"' in _panel_tag(_panels(html)["old"])


def test_card_lookup_failure_keeps_rows_in_the_repo_place(world, conn, monkeypatch, capsys):
    """한 저장소의 카드 판정이 깨지면 그 저장소 행은 가리지 못한다 — 옛 행 판(「켜도 돌지 않는다」)에 세우지 않고 제 자리 판에 두어
    탈 수(건강 줄·부제·판 머리)에 남긴다. 깨진 것은 stderr 에 한 줄 남는다."""
    real = batch._card_manifest

    def broken(repo, er):
        if repo["key"] == "edge":
            raise ValueError("깨진 선언")
        return real(repo, er)
    monkeypatch.setattr(batch, "_card_manifest", broken)
    owned, unjudged = batch._merge_card_jobs(conn)
    assert owned["edge"] == [] and unjudged == {"edge"} and owned["claude"]
    html = _page()
    assert "머지 큐 카드 잡 판정 실패(edge): ValueError: 깨진 선언" in capsys.readouterr().err
    ps = _panels(html)
    assert set(_ids(ps["old"])) == {world["gone"]}                              # edge 의 두 행은 옛 행이 아니다
    assert {world["edge_card"], world["orphan"]} <= set(_ids(ps["edge"]))
    assert _text(re.search(r'<summary class="bt-sh">(.*?)</summary>', ps["edge"], re.S).group(1)) == "EdgeSquare 실패 1 · 켜짐 2 · 꺼짐 1"
    assert _text(_health(html)).startswith("지금도 실패 2 ")                  # edge 카드 잡의 실패가 건강 줄에 남는다
    sub = _text(re.search(r'<p class="sub">(.*?)</p>', html).group(1))
    assert sub == "켜짐 6 · 지금도 실패 2 · 놓침 0 · 10분마다 확인"


def test_stale_panel_is_newest_change_first(conn, cat):
    """옛 행 판은 바뀐 때 최근 먼저 한 줄(r2 판단 39) — 탈·다음 실행 차례를 따르지 않는다."""
    older = _add(conn, "older", cat="t-gone-zz", updated="2026-11-20T10:00:00", runs=[BAD])
    newer = _add(conn, "newer", cat="t-gone-zz", on=False, updated="2026-11-25T10:00:00")
    mark_catalog_registered(conn)
    assert _ids(_panels(_page())["old"]) == [newer, older]


def test_health_line_when_all_ran(conn, cat):
    _add(conn, "core", cat="t-core", runs=[GOOD])
    mark_catalog_registered(conn)
    h = _health(_page())
    assert _text(h) == "켜진 잡은 모두 예정대로 돌았다 — 지금도 실패 0 · 놓침 0 · 7일 안 회복 0 (21:23 기준)"
    assert "bt-hp" not in h


# ── 자기 저장소 키가 빈 설치 ───────────────────────────────────────────────

def test_empty_self_repo_puts_core_rows_in_the_console_panel(conn, cat, monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))
    core = _add(conn, "core", cat="t-core", runs=[GOOD])
    out = _add(conn, "out", cat="t-out", runs=[GOOD])
    mark_catalog_registered(conn)
    html = _page()
    ps = _panels(html)
    assert list(ps) == [batch.PLACE_SELF_ADDR, "personal"]
    assert _ids(ps[batch.PLACE_SELF_ADDR]) == [core] and _ids(ps["personal"]) == [out]
    assert "<h2>관제소</h2>" in ps[batch.PLACE_SELF_ADDR] and batch.PLACE_SELF_NAME == "관제소"


# ── 조각 자리 ────────────────────────────────────────────────────────────

LINE = '<p class="meta">팀 서버가 돈다 — 리포트 <a href="https://x/r">야간</a></p>'


def _frag(monkeypatch, *items, footer=()):
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "batch.place", [("p", (lambda it=it: it)) for it in items])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "batch.footer", [("p", (lambda f=f: f)) for f in footer])


def _bottom(html):
    return html[html.index("<div data-wd-fhide>"):]


def test_placed_fragment_goes_to_the_team_server_tier(world, monkeypatch):
    _frag(monkeypatch, {"place": "edge", "at": "server", "html": LINE},
          {"place": "edge", "at": "end", "html": '<h3 id="push-metrics">집계</h3>'}, footer=['<p class="meta">바닥 줄</p>'])
    html = _page()
    edge = _panels(html)["edge"]
    tiers = _tiers(edge)
    assert [(t[0], t[1]) for t in tiers] == [("team", "here"), ("team", "server")]
    assert tiers[1][2] == "공용 · 팀 서버가 돌린다"
    box = re.search(r'<p class="bt-team" data-wd-mq="([^"]*)">(.*?)</p>', tiers[1][3], re.S)
    assert box.group(1) == "팀 서버가 돈다 — 리포트 야간"
    assert ">group<" in box.group(2) and '<a href="https://x/r">야간</a>' in box.group(2)
    assert "팀 서버가 돈다" not in _bottom(html)
    end = edge.index('<div class="bt-end" data-wd-fhide><h3 id="push-metrics">집계</h3></div>')
    assert end > edge.index('data-run="server"')
    assert '<p class="meta">바닥 줄</p>' in _bottom(html)                # 자리를 안 밝힌 조각은 바닥 그대로
    assert "push-metrics" not in _bottom(html)


def test_fragment_alone_raises_a_registered_panel_only(conn, cat, monkeypatch):
    _repo(conn, "edge", team=True)
    _add(conn, "core", cat="t-core", runs=[GOOD])
    mark_catalog_registered(conn)
    _frag(monkeypatch, {"place": "edge", "at": "server", "html": LINE})
    ps = _panels(_page())
    assert list(ps) == ["claude", "edge"]
    assert [(t[0], t[1]) for t in _tiers(ps["edge"])] == [("team", "server")]
    assert "bt-mq" not in ps["edge"] and 'data-trouble="0"' in _panel_tag(ps["edge"])
    _frag(monkeypatch, {"place": "nope-zz", "at": "server", "html": LINE}, {"place": "edge", "at": "end", "html": "<p>끝</p>"})
    html = _page()
    assert list(_panels(html)) == ["claude"]                            # 미등록 키는 판을 세우지 않는다, 끝 조각만으로도 안 선다
    assert LINE in _bottom(html) and "<p>끝</p>" in _bottom(html)


def test_bad_fragment_values_are_ignored_or_fall_to_the_bottom(world, monkeypatch):
    _frag(monkeypatch, None, "", {"place": "edge", "at": "sideways", "html": "<p>이상</p>"}, '<p class="meta">글 조각</p>')
    html = _page()
    assert "<p>이상</p>" in _bottom(html) and '<p class="meta">글 조각</p>' in _bottom(html)
    assert [(t[0], t[1]) for t in _tiers(_panels(html)["edge"])] == [("team", "here")]


def test_no_plugin_names_in_core():
    src = open(batch.__file__, encoding="utf-8").read()
    body = src[src.index("# ── 자리 판"):src.index("def render_page")]
    assert "edge" not in body.lower()


def test_bt_js_line_comes_before_the_tabs_and_panels(world):
    """판단 73 — 탭 줄·「고른 판만 보임」 CSS 가 기대는 `html.bt-js` 는 판을 그리기 전에 인라인 한 줄이 단다(Task 4)."""
    h = _page()
    assert batch.BT_JS_LINE == "<script>document.documentElement.classList.add('bt-js')</script>"
    assert h.count(batch.BT_JS_LINE) == 1
    assert h.index(batch.BT_JS_LINE) < h.index('class="bt-tabs"') < h.index("<div data-wd-tiles>")


# ── 잡의 띠(이슈 #20277) ─────────────────────────────────────────────────

def _live(monkeypatch, tmp_path, *rows):
    """등록부에 산 세션을 세운다 — `(잡 키, status, waiting_for)`. 시작은 NOW 12분 전이다."""
    import os

    import sessguard
    from helpers import write_job_state, write_session
    ms = int(_dt.datetime.fromisoformat(NOW).timestamp() * 1000) - 12 * 60000
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    for i, (key, status, wait) in enumerate(rows):
        bg = f"{i}abcdef0"
        write_session(os.environ["WATCHDOG_CLAUDE_SESSIONS"], bg + "-1", pid=4300 + i, status=status, waiting_for=wait, status_at=ms,
                      started_at=ms, name=f"batch-{key}")
        write_job_state(bg, {"state": "working"})


def _tile(html, jid):
    i = html.rindex("<article", 0, html.index(f'data-key="job-{jid}"'))
    return html[i:html.index("</article>", i)]


def _outer(tile):
    """접힌 타일에도 보이는 띠 — 타일의 접이(`</details>`) 뒤에 남는 것."""
    return tile.rsplit("</details>", 1)[1]


def _repair(conn, monkeypatch, title="빨강 <b>", tags="CI,repo:edge"):
    """`edge_pl` 을 수리 잡으로 — 그 꼬리표가 붙은 자동 수리 이슈 하나를 연다."""
    monkeypatch.setitem(batch.CATALOG, "edge_pl", {"name": "수리", "action": "session", "owner": "edge", "repair_tag": "CI"})
    conn.execute("UPDATE batch_job SET catalog_key=key WHERE key='edge_pl'")
    iid = tracker.create(conn, title, tags=f"{tags},{tracker.REPAIR_TAG}", size="S", state="open")
    conn.execute("UPDATE issue SET created=? WHERE id=?", ("2026-12-01T00:00:00", iid))
    conn.commit()
    return iid


def test_live_session_stands_under_the_folded_tile(world, monkeypatch, tmp_path):
    from helpers import fake_sessions
    fake_sessions(monkeypatch)
    _live(monkeypatch, tmp_path, ("core", "busy", ""))
    html = _page()
    out = _outer(_tile(html, world["core"]))
    assert "세션 도는 중 · 12분" in _text(out)
    assert 'href="/ai/s/claude-code/0abcdef0-1"' in out
    assert autorepair.CSS in html                                    # 꼴 없이 서면 표지가 맨글자다
    assert html.count('class="bt-live"') == 2                       # 접힌 줄 밑과 펼친 칸 맨 위(폰 시트가 복제한다)
    summary = re.search(r"<summary data-nav-main>.*?</summary>", _tile(html, world["core"]), re.S).group(0)
    assert "ar-ses" not in summary and "<a " not in summary          # 누르는 자리 하나 안에 링크를 두지 않는다


def test_badge_has_no_link_without_a_session_provider(world, monkeypatch, tmp_path):
    import plugin_registry
    import sessionref
    monkeypatch.delitem(plugin_registry.PROVIDERS, sessionref.NAME, raising=False)
    _live(monkeypatch, tmp_path, ("core", "busy", ""))
    out = _outer(_tile(_page(), world["core"]))
    assert "세션 도는 중" in out and "<a " not in out


def test_repair_line_stands_under_the_badge_with_one_talk_link(conn, world, monkeypatch, tmp_path):
    from helpers import fake_sessions
    fake_sessions(monkeypatch)
    iid = _repair(conn, monkeypatch)
    _live(monkeypatch, tmp_path, ("edge_pl", "busy", ""))
    out = _outer(_tile(_page(), world["edge_pl"]))
    assert out.index("세션 도는 중") < out.index(f"#{iid} 빨강 &lt;b&gt;") < out.index("수리 중 · 12분")
    assert out.count("대화 열기") == 1


def test_stuck_line_stands_without_a_session(conn, world, monkeypatch):
    _repair(conn, monkeypatch)
    conn.execute("UPDATE batch_job SET enabled=0 WHERE key='edge_pl'")
    conn.commit()
    out = _outer(_tile(_page(), world["edge_pl"]))
    assert "막힘 · 수리 세션이 안 뜸" in out and "세션 도는 중" not in out


def test_issue_without_a_matching_job_is_not_on_this_screen(conn, world, monkeypatch):
    _repair(conn, monkeypatch, tags="repo:edge")
    assert "ar-line" not in _root(_page())


def test_no_session_and_no_line_means_the_same_markup(world, monkeypatch):
    html = _root(_page())
    monkeypatch.setattr(batch, "live_strips", lambda conn, now: {})
    assert html == _root(_page()) and "bt-live" not in html and "ar-" not in html


@pytest.mark.parametrize("broken", ["registry", "lines", "session"])
def test_unreadable_strip_never_takes_the_page_down(world, monkeypatch, tmp_path, broken):
    import autorepair
    import sessguard

    def boom(*a, **k):
        raise sessguard.RegistryError("x") if broken == "registry" else RuntimeError("x")
    plain = _root(_page())
    if broken != "registry":
        _live(monkeypatch, tmp_path, ("core", "busy", ""))
    monkeypatch.setattr(*{"registry": (sessguard, "registry_rows"), "lines": (autorepair, "lines"),
                          "session": (autorepair, "job_sessions")}[broken], boom)
    assert _root(_page()) == plain


def test_registry_and_lines_are_read_once_a_page(world, monkeypatch):
    import autorepair
    seen = []
    for name in ("read_live", "lines"):
        real = getattr(autorepair, name)
        monkeypatch.setattr(autorepair, name, lambda *a, _r=real, _n=name, **k: seen.append(_n) or _r(*a, **k))
    _page()
    assert seen == ["read_live", "lines"]


def test_fold_with_a_strip_inside_is_open(conn, world, monkeypatch, tmp_path):
    for i in range(batch.ON_SHOWN + 1):
        _add(conn, f"more{i}", cat="t-core", runs=[GOOD])
    last = re.findall(r'data-key="job-(\d+)"', _page().split('class="bt-more"')[1])[0]
    assert '<details class="bt-more" open>' not in _page()
    key = conn.execute("SELECT key FROM batch_job WHERE id=?", (last,)).fetchone()[0]
    _live(monkeypatch, tmp_path, (key, "busy", ""))
    assert '<details class="bt-more" open>' in _page()
