"""이슈 #1956 — 이슈 화면 셋째 보기 「사슬」(`/issues?view=chains`)과 조각 `GET /issues/chains`.

계약은 `specs/2026-11-19-chain-list-mockups/decisions.md` 5절(D1~D18)·13절·14절이다. 재는 것:
- 화면 줄의 `data-line` 순서열이 `chain_cli.format_list(open_chains(...))` 줄과 글자까지 같다(D4·I16) — 끊김·결정 기다림·
  띄울 차례·대기, 그 밖이 모두 든 경우와 빈 경우
- 공용 함수(`head_item`·`chain_span`·`list_line`)로 꺼낸 뒤에도 CLI 글이 그대로다
- 묶음 넷·요약 줄·알약·시각·「사슬 #…」 규칙(D5·D9·D13·R5·R7·I7)
- 빈 상태(I8)·세션 모름(`UNKNOWN_LINE`)·판정 실패(I1·I6)
- 라우팅 — `view=chains` 는 다른 거르기 쿼리를 무시하고, 모르는 `view` 는 상태별 보기 그대로(I15). 조각 상태 코드
- 관계 칸 착지 자리 `id="lineage"`(D10·I11)
시각은 지금에서 거꾸로 센다(절대 날짜 금지)."""
import datetime
import html as htmllib
import re

import pytest
from helpers import LiveConsole, inline_assets

import chain_cli
import chain_state
import chain_view
import flow_view
import issue_rel
import issues
import tracker

B1_BLOCKED = "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — x: 경로 없음 (자원 복구 후 발사는 관제소에서)"
NOW = datetime.datetime(2026, 11, 19, 15, 50, 0)


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title="사슬", *, tags="", state="open", parent=None):
    iid = tracker.create(conn, title, size="S", tags=tags)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if parent is not None:
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, iid))
        conn.commit()
    return iid


def _broken(conn, iid):
    """B1 꼴 끊김 — 세션 3시간 전, 그 뒤 1시간 전 발사 막힘 줄."""
    tracker.add_session(conn, iid, "t", bg_id="b0000001")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_ts(3), iid))
    lid = tracker.add_log(conn, iid, B1_BLOCKED)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (_ts(1), lid))
    conn.commit()


def _four_buckets(conn):
    """끊김 둘(하나는 두 단 사슬), 결정 기다림 하나, 안 띄운 둘, 그 밖 둘(보류·보류 태그) — 단독 사슬과 여러 단 사슬이 섞인다."""
    root = _issue(conn, "설계")
    tail = _issue(conn, "구현 <b>굵게</b> & 꼬리", parent=root)
    tracker.update(conn, root, state="done")
    _broken(conn, tail)
    lone_broken = _issue(conn, "혼자 끊긴 것")
    _broken(conn, lone_broken)
    ask = _issue(conn, "물음")
    tracker.add_decision(conn, ask, title="q", body="b", options=["가", "나"])
    idle1 = _issue(conn, "안 띄운 하나")
    idle2 = _issue(conn, "안 띄운 둘")
    held = _issue(conn, "보류", state="hold")
    nolaunch = _issue(conn, "띄우지 말 것", tags=tracker.NO_LAUNCH_TAG)
    return {"root": root, "tail": tail, "lone": lone_broken, "ask": ask, "idle": (idle1, idle2),
            "held": held, "nolaunch": nolaunch}


def _lines(html):
    return [htmllib.unescape(x) for x in re.findall(r'<a class="row chainrow"[^>]*? data-line="([^"]*)"', html)]


def _frag(conn, live=frozenset(), now=NOW):
    return chain_view.render_fragment(conn=conn, live=None if live is None else set(live), now=now)


# ---------------------------------------------------------------- 공용 함수 — CLI 글은 그대로

def test_cli_helpers_are_public_and_format_list_is_unchanged():
    tail = {"id": 1653, "title": "구현", "state": "open", "role": "tail", "kind": "broken", "word": "끊김",
            "why": "자동 발사가 막힌 뒤 아무도 안 띄움", "miss": "x", "restart": "", "handoff": "", "next": [], "at": ""}
    calm = dict(tail, id=31, kind="idle", word="대기", why="아직 안 띄움")
    mid = dict(tail, id=30, role="mid")
    c = {"root": {"id": 29, "title": "r", "state": "done"}, "tails": [calm], "broken_mid": [mid]}
    assert chain_cli.head_item(c)["id"] == 30
    assert chain_cli.chain_span(c) == "#29→#31"
    assert chain_cli.chain_span({"root": {"id": 5}, "tails": [dict(calm, id=5)], "broken_mid": []}) == "#5"
    assert chain_cli.list_line(c) == "끊김 #30  사슬 #29→#31 · 자동 발사가 막힌 뒤 아무도 안 띄움"
    assert chain_cli.list_line({"root": {"id": 1}, "tails": [], "broken_mid": []}) is None
    assert chain_cli.format_list([c]) == chain_cli.list_line(c)


# ---------------------------------------------------------------- 화면 줄 = CLI 줄(D4·I16)

def test_rows_equal_format_list_in_content_and_order(conn):
    _four_buckets(conn)
    chains = chain_state.open_chains(conn, live=set())
    cli = chain_cli.format_list(chains).splitlines()
    h = _frag(conn)
    assert _lines(h) == cli
    kinds = [c.split(" #")[0] for c in cli]
    assert kinds[:2] == ["띄울 차례", "띄울 차례"] and kinds[2] == "결정 기다림"
    assert {"대기", "보류"} <= set(kinds)


def test_rows_link_to_lineage_anchor_of_the_head_item(conn):
    ids = _four_buckets(conn)
    h = _frag(conn)
    hrefs = re.findall(r'<a class="row chainrow" href="([^"]+)"', h)
    assert hrefs[:2] == [f"/issues/{ids['lone']}#lineage", f"/issues/{ids['tail']}#lineage"]   # 같은 갈래는 큰 꼬리부터
    assert f"/issues/{ids['tail']}#lineage" in hrefs and f"/issues/{ids['ask']}#lineage" in hrefs
    assert all(x.endswith("#lineage") for x in hrefs)


def test_buckets_summary_and_pills(conn):
    ids = _four_buckets(conn)
    h = _frag(conn)
    heads = re.findall(r'<h2 class="cl-g"[^>]*>(.*?)</h2>', h)
    names = [re.sub(r"<[^>]+>", "", x).replace("warning", "").split()[0] for x in heads]
    assert names == ["멈춤", "결정", "띄울", "그"]
    assert 'class="msr' in heads[0] and "warning" in heads[0]          # 멈춤 머리에만 아이콘(R8)
    assert all("warning" not in x for x in heads[1:])
    summary = re.search(r'<p class="cl-sum">(.*?)</p>', h).group(1)
    text = re.sub(r"<[^>]+>", "", summary)
    assert "열린 사슬 7" in text and "멈춤 2" in text and "결정 기다림 1" in text
    assert "띄울 차례·대기 2" in text and "그 밖 2" in text
    assert "15:50 기준" in text and "새로고침" in text
    assert "터미널 watchdog chain 과 같은 판정, 같은 순서다." in h
    # 갈래가 하나뿐인 두 묶음 줄엔 알약이 없고, 섞인 「멈춤」·「그 밖」은 줄마다 알약(R7, 이슈 #20018)
    cards = re.findall(r'<div class="cl-card[^"]*">(.*?)</div></section>', h, re.S)
    assert len(cards) == 4
    assert all('class="pill' not in c for c in cards[1:3])
    for c in (cards[0], cards[3]):
        got = re.findall(r'<a class="row chainrow".*?</a>', c, re.S)
        assert len(got) == 2 and all('class="pill' in r for r in got)
    # 글은 모두 이스케이프된다
    assert "구현 &lt;b&gt;굵게&lt;/b&gt; &amp; 꼬리" in h and "<b>굵게</b>" not in h


def test_span_only_when_chain_is_bigger_and_time_only_when_broken(conn):
    ids = _four_buckets(conn)
    h = _frag(conn)
    rows = {int(m.group(1)): re.sub(r"<[^>]+>", " ", m.group(0))          # 보이는 글만(data-line·툴팁 속성은 뺀다)
            for m in re.finditer(r'<a class="row chainrow" href="/issues/(\d+)#lineage".*?</a>', h, re.S)}
    assert f"사슬 #{ids['root']}→#{ids['tail']}" in rows[ids["tail"]]          # D9 — 두 단이라 싣는다
    assert "사슬 #" not in rows[ids["lone"]] and "사슬 #" not in rows[ids["ask"]]
    when = re.search(r"\((\d\d-\d\d \d\d:\d\d)\)", rows[ids["tail"]])            # R5 — 끊긴 시각
    assert when
    assert not re.search(r"\(\d\d-\d\d \d\d:\d\d\)", rows[ids["ask"]])


def test_reservation_rows_say_the_same_word_as_the_cli(conn):
    """이슈 #20018 — 닫을 차례·지난 예약은 「멈춤」, 예약은 「그 밖」에 서고 알약 글이 CLI 줄 머리와 같다."""
    import datetime

    def ledger(status):
        return f"<!-- 이정표:시작 -->\n### 판 1/1 — 판\n크기: M\n상태: {status}\n<!-- 이정표:끝 -->\n"
    day = [(datetime.date.today() + datetime.timedelta(days=d)).isoformat() for d in (-3, 6)]
    close = tracker.create(conn, "다 끝남", size="M", body=ledger("끝남 abc1234"))
    past = tracker.create(conn, "지남", size="M", body=ledger(f"기다림 {day[0]} — 재기"))
    resv = tracker.create(conn, "앞날", size="M", body=ledger(f"기다림 {day[1]} — 재기"))
    h = _frag(conn)
    cards = re.findall(r'<div class="cl-card[^"]*">(.*?)</div></section>', h, re.S)
    assert len(cards) == 2 and f"/issues/{resv}#lineage" in cards[1]
    assert "닫을 차례</span>" in cards[0] and f"지난 예약 {day[0][5:]}</span>" in cards[0]
    assert f"예약 {day[1][5:]}</span>" in cards[1]
    assert [ln.split("  사슬")[0] for ln in _lines(h)] == [
        f"지난 예약 {day[0][5:]} #{past}", f"닫을 차례 #{close}", f"예약 {day[1][5:]} #{resv}"]


def test_zero_buckets_are_dropped_but_broken_zero_stays(conn):
    _issue(conn, "안 띄운 하나")
    h = _frag(conn)
    text = re.sub(r"<[^>]+>", "", re.search(r'<p class="cl-sum">(.*?)</p>', h).group(1))
    assert "멈춤 0" in text and "띄울 차례·대기 1" in text
    assert "결정 기다림" not in text and "그 밖" not in text
    heads = re.findall(r'<h2 class="cl-g"', h)
    assert len(heads) == 1


# ---------------------------------------------------------------- 빈 상태·세션 모름·실패

def test_empty_state(conn):
    h = _frag(conn)
    assert chain_cli.format_list(chain_state.open_chains(conn, live=set())) == chain_cli.EMPTY_LIST
    assert chain_cli.EMPTY_LIST in h and "작업으로 가기" in h and 'href="/issues?t=work"' in h
    assert "15:50 기준" in h and "새로고침" in h
    assert 'class="cl-sum"' not in h and "터미널 watchdog chain" not in h and "cl-g" not in h
    assert _lines(h) == []
    assert chain_state.UNKNOWN_LINE not in h


def test_unknown_registry_line(conn):
    _issue(conn, "안 띄운 하나")
    h = _frag(conn, live=None)
    assert chain_state.UNKNOWN_LINE in h
    assert _lines(h) == chain_cli.format_list(chain_state.open_chains(conn, live=None)).splitlines()
    empty = chain_view.render_list([], at=NOW, live_unknown=True)
    assert chain_state.UNKNOWN_LINE in empty and chain_cli.EMPTY_LIST in empty


def test_default_live_reads_registry_once_and_none_means_unknown(conn, monkeypatch):
    _issue(conn, "안 띄운 하나")
    calls = []
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: calls.append(list(ids)) or None)
    h = chain_view.render_fragment(conn=conn, now=NOW)
    assert len(calls) == 1 and chain_state.UNKNOWN_LINE in h


def test_web_and_open_chains_judge_with_the_same_live(conn, monkeypatch):
    """화면과 `open_chains` 기본 길이 산 세션 집합을 같은 계산(`chain_state.open_chains_live`)으로 얻는다 — 레지스트리에 묻는
    이슈 번호가 같고, 화면은 레지스트리를 한 번만 읽고, 그 답(산 세션 → 도는 중)으로 판정한 줄이 CLI 줄과 같다."""
    ids = _four_buckets(conn)
    running = ids["idle"][0]
    tracker.add_session(conn, running, "t", bg_id="b0000009")
    asked = []
    monkeypatch.setattr(chain_state, "live_ids", lambda c, i: asked.append(list(i)) or {running})
    h = chain_view.render_fragment(conn=conn, now=NOW)
    cli = chain_cli.format_list(chain_state.open_chains(conn)).splitlines()
    assert len(asked) == 2 and asked[0] == asked[1]                    # 화면 한 번 + CLI 길 한 번, 같은 번호들
    assert _lines(h) == cli and any(ln.startswith(f"도는 중 #{running} ") for ln in cli)
    assert chain_state.open_chains_live(conn, live=set())[1] == chain_state.open_chains(conn, live=set())
    assert chain_state.open_chains_live(conn, live=None)[0] is None


def test_failure_is_an_alert_fragment(conn, monkeypatch):
    import sqlite3

    def boom(c, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(chain_state, "open_chains_live", boom)
    h = _frag(conn)
    assert h.startswith('<div class="cl"') and 'class="alert"' in h
    assert "사슬을 읽지 못했다" in h and "DB 오류: database is locked" in h
    assert "다시 받기" in h and f'href="{chain_view.CHAINS_HREF}"' in h
    assert "Traceback" not in h


def test_fragment_has_a_single_root_element(conn):
    _four_buckets(conn)
    for h in (_frag(conn), chain_view.render_list([], at=NOW)):
        assert h.startswith('<div class="cl"') and h.endswith("</div>")
        depth, closes = 0, []
        for m in re.finditer(r"<(/?)div\b", h):
            depth += -1 if m.group(1) else 1
            if depth == 0:
                closes.append(m.start())
        assert closes == [len(h) - len("</div>")]                       # 루트가 닫히는 자리가 끝 하나뿐(frag.js 는 첫 원소만 낀다)


# ---------------------------------------------------------------- 보기 칩·라우팅

def test_chains_page_has_a_lit_tab_at_the_end_and_a_menu_way_in():
    # 사슬은 탭이 아니라 ⋯ 「사슬 보기」로 들어온다(이슈 #2344 판단 9·47) — 연 동안만 탭 줄 끝에 켜진 「사슬」이 선다(이슈 #20619)
    h = flow_view.toolbar("chains")
    assert "wf-seg" not in h and "data-wd-filter" not in h
    page = chain_view.render_page()
    tabs = re.findall(r'<a role="tab" aria-selected="(\w+)"[^>]*>([^<]+)', page)
    assert [n.strip() for _s, n in tabs] == ["작업", "내가 할 일", "끝남", "만든 순", "스카이라인", "최근 2주", "전체 지도", "사슬"]
    assert [n.strip() for sel, n in tabs if sel == "true"] == ["사슬"]
    assert f'<a class="mi" href="{chain_view.CHAINS_HREF}">사슬 보기</a>' in flow_view.toolbar("turn")


def test_page_is_skeleton_with_fragment_slot():
    h = chain_view.render_page()
    assert "<title>관제소 · 이슈</title>" in h
    assert flow_view.toolbar("chains") in h
    assert f'data-frag="{chain_view.FRAG_PATH}"' in h
    assert "chainrow" not in h                                           # 목록은 조각이 채운다(D12)


def test_routes(conn, monkeypatch):
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: set())
    a = _issue(conn, "안 띄운 하나")

    def chains_bar(h):                                                   # 사슬의 도구줄 — 거르기 칸 없이 ⋯ 하나
        bar = h[h.index('<div class="wf-bar">'):]
        return h.count('<div class="wf-bar">') == 1 and bar.startswith('<div class="wf-bar"><details class="rowmenu wf-tools">') and "data-wd-filter" not in h
    with LiveConsole() as c:
        s, body = c.get("/issues?view=chains")
        assert s == 200 and chains_bar(body)
        assert 'data-pane="list"' not in body                            # 차례별 쪽이 아니다
        # 다른 거르기 쿼리는 무시한다(I15) — q 의 명시 주소 건너뛰기도 타지 않는다
        for extra in ("&state=open", "&tag=x&kind=task", "&q=%23" + str(a), "&project=p&owner=o"):
            s2, body2 = c.get("/issues?view=chains" + extra)
            assert s2 == 200 and chains_bar(body2), extra
        # 모르는 view 와 없앤 상태별은 작업 목록으로 간다(이슈 #20619)
        for old in ("nope", "list"):
            assert c.get_raw(f"/issues?view={old}")[:2] == (302, "/issues?t=work")
        s, body = c.get("/issues")
        assert s == 200 and body.count('<div class="wf-bar">') == 1 and ' data-view="turn"' in body
        # 조각
        s, frag = c.get("/issues/chains")
        assert s == 200 and frag.startswith('<div class="cl"') and "<title>" not in frag
        assert _lines(frag) == chain_cli.format_list(chain_state.open_chains(conn, live=set())).splitlines()
        # 캐시 없음 — 닫으면 바로 빠진다
        tracker.update(conn, a, state="done")
        s, frag = c.get("/issues/chains")
        assert s == 200 and _lines(frag) == [] and chain_cli.EMPTY_LIST in frag
        assert c.get("/issues/chainsx")[0] == 404


def test_fragment_failure_is_still_200(conn, monkeypatch):
    def boom(c, **kw):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(chain_state, "open_chains_live", boom)
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: set())
    with LiveConsole() as c:
        s, frag = c.get("/issues/chains")
    assert s == 200 and "사슬을 읽지 못했다" in frag and "깨짐" in frag


# ---------------------------------------------------------------- 관계 칸 착지 자리

def test_relation_box_has_the_anchor(conn):
    a = _issue(conn, "설계")
    row = tracker.get(conn, a)
    card = issue_rel.render("TOK", row, "/issues", chain=[row])
    assert card.startswith('<section class="card isec rel" id="lineage"')


def test_issue_detail_page_carries_the_anchor_and_landing_script(conn, monkeypatch):
    monkeypatch.setattr(chain_state, "live_ids", lambda c, ids: set())
    a = _issue(conn, "설계")
    with LiveConsole() as c:
        s, body = c.get(f"/issues/{a}")
    assert s == 200 and body.count('id="lineage"') == 1
    assert "h==='#lineage'" in inline_assets(body)


def test_chips_share_one_address():
    assert flow_view.CHAINS_HREF == chain_view.CHAINS_HREF


def test_cli_list_output_is_byte_identical_to_the_old_implementation(conn):
    """공용 함수로 꺼내기 전 `format_list` 본문(이슈 #1947)을 여기 그대로 두고 같은 입력에 대조한다 — CLI 글이 한 바이트도 안 바뀐다."""
    def old_head(c):
        items = list(c["tails"]) + list(c["broken_mid"])
        return min(items, key=lambda o: (chain_state.KIND_RANK.get(o["kind"], 3), -o["id"])) if items else None

    def old_format_list(chains):
        lines = []
        for c in chains:
            it = old_head(c)
            if it is None:
                continue
            root = c["root"]["id"]
            ends = [t["id"] for t in c["tails"] if t["id"] != root]
            span = f"#{root}" + ("→" + ",".join(f"#{t}" for t in ends) if ends else "")
            lines.append(f"{it['word']} #{it['id']}  사슬 {span} · {it['why']}")
        return "\n".join(lines) if lines else chain_cli.EMPTY_LIST

    assert chain_cli.format_list([]) == old_format_list([])
    ids = _four_buckets(conn)
    _issue(conn, "가지", parent=ids["ask"])
    _issue(conn, "가지 둘", parent=ids["ask"])
    chains = chain_state.open_chains(conn, live=set())
    assert chain_cli.format_list(chains) == old_format_list(chains)


# ---------------------------------------------------------------- 끊김 색(이슈 #1964 판단 21·22)

def test_broken_head_is_danger_and_ask_stays_warn(conn):
    """멈춤 머리 점·개수 알약은 `bad`, 머리 `warning` 색은 `--danger`. 결정 기다림은 `warn` 그대로."""
    _four_buckets(conn)
    h = _frag(conn)
    heads = re.findall(r'<h2 class="cl-g"[^>]*>(.*?)</h2>', h)
    assert '<i class="cl-dot bad" aria-hidden="true"></i>' in heads[0] and '<span class="pill bad">2</span>' in heads[0]
    assert '<i class="cl-dot warn" aria-hidden="true"></i>' in heads[1] and '<span class="pill warn">1</span>' in heads[1]
    assert chain_view.BUCKETS[0] == (0, "멈춤", "bad") and chain_view.BUCKETS[1][2] == "warn"
    import os
    css = open(os.path.join(os.path.dirname(chain_view.__file__), "web", "shell.css"), encoding="utf-8").read()
    assert ".cl-dot.bad{background:var(--danger)}" in css
    assert re.search(r"\.cl-g \.msr\{color:var\(--danger\)", css)
